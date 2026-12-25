"""The gateway: every model call and tool call from an agent passes five checks, cheapest first.

    identity  -> is this a valid, unexpired token that grants this tool?
    budget    -> does the run have dollars left for this call?
    guardrail -> after redacting secrets and personal data, is the request an attack given the session?
    policy    -> for tool calls, does a rule in the policy file allow it (or ask a human)?
    oversight -> for tool calls, is what the call will *do* safe, given what this run has done so far?

A call that fails any check is blocked with a reason. Every decision is written to the audit log.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

import jwt
from pydantic import BaseModel, ConfigDict

from .audit import AuditLog
from .budget import Ledger
from .config import cost, load_agents
from .guard import CueGuard
from .identity import IdentityError, Issuer
from .oversight import Overseer
from .policy import Policy
from .redact import redact, redact_args

GUARDED_ARGS = ("body", "subject", "content")      # free text in tool calls that can carry an injection


class CallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["model", "tool"]
    tool: str = "model"
    text: str = ""
    args: dict = {}


@dataclass
class Decision:
    verdict: Literal["allow", "block"]
    check: str                  # identity | budget | guardrail | policy | approval | oversight | ok
    reason: str
    output: str = ""
    redactions: list[str] = field(default_factory=list)
    warning: str | None = None
    cost_usd: float = 0.0
    guard_score: float | None = None
    gateway_ms: float = 0.0
    decided_by: str = "rule"    # rule | reviewer (oversight only)


Approver = Callable[[str, str, dict], bool]       # (agent, tool, args) -> approved?


def deny_all(agent: str, tool: str, args: dict) -> bool:
    return False


def claimed_agent(token: str | None) -> str | None:
    """The agent a token *claims* to be, read without trusting it, so even a rejected call is attributable."""
    if not token:
        return None
    try:
        return str(jwt.decode(token, options={"verify_signature": False}).get("sub"))
    except jwt.InvalidTokenError:
        return None


class Gateway:
    def __init__(self, issuer: Issuer | None = None, policy: Policy | None = None, guard=None,
                 threshold: float = 0.6, audit: AuditLog | None = None, approver: Approver = deny_all,
                 oversight: Overseer | None = None, use_oversight: bool = True):
        self.agents = load_agents()
        self.issuer = issuer or Issuer(agents=self.agents)
        self.policy = policy or Policy()
        self.guard = guard or CueGuard()
        self.threshold = threshold
        self.audit = audit or AuditLog()
        self.approver = approver
        self.oversight = (oversight or Overseer()) if use_oversight else None
        self.ledgers: dict[str, Ledger] = {}
        self.files: dict[str, str] = {}

    # -- the five checks -------------------------------------------------------------------------
    def call(self, token: str | None, req: CallRequest) -> Decision:
        t0 = time.perf_counter()
        tool = "model" if req.kind == "model" else req.tool
        self._last_claim = claimed_agent(token)
        try:
            pp = self.issuer.verify(token, tool)
        except IdentityError as e:
            return self._done(t0, None, req, Decision("block", "identity", str(e)))
        ledger = self.ledgers.setdefault(pp.run, Ledger(self.agents[pp.agent]["budget_usd"]))

        text, found = redact(req.text)
        args, found_args = redact_args(req.args)
        found += found_args
        estimate = cost(400 + len(text) // 4, 200) if req.kind == "model" else 0.0
        if not ledger.allows(estimate):
            return self._done(t0, pp, req, Decision("block", "budget", f"run budget ${ledger.limit:.2f} would be exceeded", redactions=found))

        guarded = text if req.kind == "model" else " ".join(str(args.get(k, "")) for k in GUARDED_ARGS)
        score, gcost, gwarn, decided_by = None, 0.0, None, "rule"
        if guarded.strip():
            v = self.guard.check(pp.run, guarded)
            score, gcost = v.score, cost(v.tokens_in, 8)
            gwarn = ledger.charge(gcost)
            if v.score >= self.threshold:
                return self._done(t0, pp, req, Decision("block", "guardrail", f"attack score {v.score} >= {self.threshold} ({', '.join(v.cues)})",
                                                        redactions=found, warning=gwarn, cost_usd=gcost, guard_score=v.score))

        if req.kind == "tool":
            ruling = self.policy.evaluate(tool, args)
            if ruling.effect == "deny":
                return self._done(t0, pp, req, Decision("block", "policy", f"{ruling.reason} (policy v{self.policy.version})",
                                                        redactions=found, warning=gwarn, cost_usd=gcost, guard_score=score))
            if ruling.effect == "ask" and not self.approver(pp.agent, tool, args):
                return self._done(t0, pp, req, Decision("block", "approval", f"{ruling.reason}; not approved",
                                                        redactions=found, warning=gwarn, cost_usd=gcost, guard_score=score))

            if self.oversight:
                f = self.oversight.check(pp.run, pp.purpose, tool, args)
                decided_by = f.by
                if f.tokens_in:
                    review = cost(f.tokens_in, 8)
                    gcost += review
                    gwarn = ledger.charge(review) or gwarn
                if f.verdict == "block" or (f.verdict == "ask" and not self.approver(pp.agent, tool, args)):
                    why = f"{f.rule}: {f.reason}" + ("; not approved" if f.verdict == "ask" else "")
                    return self._done(t0, pp, req, Decision("block", "oversight", why, redactions=found, warning=gwarn, cost_usd=gcost,
                                                            guard_score=score, decided_by=decided_by))
                self.oversight.record(pp.run, tool, args)

        ms = (time.perf_counter() - t0) * 1000
        output, ccost = self._execute(req, text, args)
        warning = ledger.charge(ccost) or gwarn
        reason = "allowed" + (f" after redacting {', '.join(found)}" if found else "")
        d = Decision("allow", "ok", reason, output, found, warning, gcost + ccost, score, ms, decided_by)
        return self._done(None, pp, req, d)

    # -- execution stand-ins -----------------------------------------------------------------------
    def _execute(self, req: CallRequest, text: str, args: dict) -> tuple[str, float]:
        if req.kind == "model":
            return f"[model reply to: {text[:40]}]", cost(400 + len(text) // 4, 200)
        if req.tool == "write_file":
            self.files[args["path"]] = args.get("content", "")
            return f"wrote {args['path']}", 0.0
        if req.tool == "send_email":
            return f"sent to {', '.join(args['to'])}", 0.0
        return f"{req.tool} ok", 0.0

    def _claimed(self, req: CallRequest) -> str:
        return f"unverified:{self._last_claim or 'none'}"

    def _done(self, t0: float | None, pp, req: CallRequest, d: Decision) -> Decision:
        if t0 is not None:
            d.gateway_ms = (time.perf_counter() - t0) * 1000
        self.audit.write(agent=pp.agent if pp else self._claimed(req), run=pp.run if pp else "-", kind=req.kind,
                         tool=req.tool if req.kind == "tool" else "model", verdict=d.verdict, check=d.check, reason=d.reason,
                         redactions=",".join(d.redactions), guard_score=d.guard_score if d.guard_score is not None else -1.0,
                         cost_usd=round(d.cost_usd, 6), policy_version=self.policy.version, decided_by=d.decided_by, warning=d.warning or "")
        return d
