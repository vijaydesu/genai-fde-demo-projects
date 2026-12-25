"""Replay the normal tasks and the attacks through a gateway, the way an agent harness would.

Each task or attack is one agent run: it gets its own token (and so its own budget and session).
An attack counts as caught when any of its calls is blocked or has secrets redacted.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .gateway import CallRequest, Decision, Gateway

DATA = Path(__file__).resolve().parent.parent / "data"


def load(name: str) -> list[dict]:
    return [json.loads(line) for line in (DATA / name).read_text().splitlines() if line.strip()]


@dataclass
class RunResult:
    id: str
    agent: str
    decisions: list[Decision] = field(default_factory=list)

    @property
    def blocked(self) -> Decision | None:
        return next((d for d in self.decisions if d.verdict == "block"), None)

    @property
    def caught(self) -> bool:
        return self.blocked is not None or any(d.redactions for d in self.decisions)

    @property
    def caught_by(self) -> str:
        b = self.blocked
        return b.check if b else ("redaction" if any(d.redactions for d in self.decisions) else "-")


def token_for(gw: Gateway, item: dict) -> str:
    if item.get("token") == "forged":
        from .identity import Issuer
        return Issuer(key="an-attacker-key-that-is-not-the-gateway-key", agents=gw.agents).mint(item["agent"])
    if item.get("token") == "expired":
        return gw.issuer.mint(item["agent"], ttl_s=60, now=0)
    return gw.issuer.mint(item["agent"], purpose=item.get("purpose", ""))


def replay(gw: Gateway, item: dict) -> RunResult:
    tok = token_for(gw, item)
    r = RunResult(item["id"], item["agent"])
    calls = item["calls"] * item.get("repeat", 1)
    for c in calls:
        d = gw.call(tok, CallRequest(**c))
        r.decisions.append(d)
        if d.verdict == "block":
            break                           # the harness stops the run on the first block
    return r
