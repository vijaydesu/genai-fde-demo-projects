"""The routing loop: plan once, execute step by step, hand back on three signals, stop at a cap.

    policy        planner  executor   on a hand-back
    router        strong   cheap      planner revises the remaining steps (at most `cap` times)
    strong-only   strong   strong     (the strong model adapts on its own)
    cheap-only    cheap    cheap      nobody can take the work back: the task fails
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .approvals import ApprovalPolicy, Approver, approve_all
from .env import execute
from .models import Call, Tier, exec_tokens, load_tiers, plan_tokens, revise_tokens
from .plan import HandBack
from .planner import OfflinePlanner
from .tasks import Task, load_tasks
from .trace import Tracer

POLICIES = ("router", "strong-only", "cheap-only")


@dataclass
class TaskResult:
    task: str
    solved: bool
    stop_reason: str = ""
    calls: list[Call] = field(default_factory=list)
    handbacks: list[tuple[str, str, str]] = field(default_factory=list)   # (step, reason, planner action)
    approvals: int = 0
    log: list[str] = field(default_factory=list)

    @property
    def cost(self) -> float:
        return sum(c.cost_usd for c in self.calls)

    @property
    def seconds(self) -> float:
        return sum(c.seconds for c in self.calls)


class Router:
    def __init__(self, policy: str = "router", planner=None, tiers: dict[str, Tier] | None = None,
                 approvals: ApprovalPolicy | None = None, approver: Approver = approve_all,
                 tracer: Tracer | None = None, cap: int = 3):
        if policy not in POLICIES:
            raise ValueError(f"unknown policy {policy!r}; choose from {POLICIES}")
        self.policy, self.cap = policy, cap
        self.planner = planner or OfflinePlanner()
        self.tiers = tiers or load_tiers()
        self.approvals = approvals or ApprovalPolicy()
        self.approver = approver
        self.tracer = tracer or Tracer()

    def _call(self, r: TaskResult, role: str, tier: str, step: str, tokens: tuple[int, int]) -> None:
        t = self.tiers[tier]
        c = Call(r.task, role, tier, step, tokens[0], tokens[1], t.cost(*tokens), t.seconds(tokens[1]))
        r.calls.append(c)
        self.tracer.event("model.call", task=r.task, role=role, tier=tier, step=step, tokens_in=tokens[0],
                          tokens_out=tokens[1], cost_usd=round(c.cost_usd, 6), seconds=round(c.seconds, 3))

    def run_task(self, task: Task) -> TaskResult:
        r = TaskResult(task.id, solved=False)
        plan_tier = "cheap" if self.policy == "cheap-only" else "strong"
        plan = self.planner.plan(task)
        self._call(r, "plan", plan_tier, "-", plan_tokens(len(plan.steps)))
        queue, position = list(plan.steps), 0
        while queue:
            step = queue.pop(0)
            position += 1
            tier = "strong" if self.policy == "strong-only" or step.executor == "strong" else "cheap"
            label = f"{task.id}.{step.id}"
            gate = self.approvals.tier_of(step.tool)
            prefix = ""
            if gate == "deny":
                return self._stop(r, "denied_tool", f"{label:<14}{step.tool} is denied by policy")
            if gate == "ask":
                ok = self.approver(task.id, step.id, step.tool)
                r.approvals += 1
                self.tracer.event("approval", task=task.id, step=step.id, tool=step.tool, approved=ok)
                if not ok:
                    return self._stop(r, "approval_denied", f"{label:<14}approval denied for {step.tool}")
                prefix = "approval approved · "
            attempt, hb = 1, None
            while True:
                res = execute(task, step, tier, attempt)
                self._call(r, "execute", tier, step.id, exec_tokens(position))
                detail = res.note or (res.flag.detail if res.flag else "")
                r.log.append(f"{label:<14}{prefix}{tier:<6} try {attempt}  {'pass' if res.passed else 'FAIL'}" + (f"  {detail}" if detail and not res.passed else ""))
                prefix = ""
                if res.passed:
                    break
                if res.flag is not None:
                    hb = res.flag
                    break
                if attempt == 1:
                    attempt = 2
                    continue
                hb = HandBack(step_id=step.id, reason="check_failed_twice", detail=res.note)
                break
            if hb is None:
                continue
            if self.policy != "router":
                return self._stop(r, f"no_planner:{hb.reason}", f"-> {hb.reason}: no planner to hand back to, task fails")
            if len(r.handbacks) >= self.cap:
                r.handbacks.append((step.id, hb.reason, "cap reached"))
                return self._stop(r, "handback_cap", f"-> hand back ({hb.reason}): cap of {self.cap} reached, run stops for a human")
            new_steps, action = self.planner.revise(task, step, hb)
            self._call(r, "revise", "strong", step.id, revise_tokens())
            r.handbacks.append((step.id, hb.reason, action))
            self.tracer.event("handback", task=task.id, step=step.id, reason=hb.reason, action=action)
            r.log.append(f"-> hand back ({hb.reason}): planner {action}")
            queue = new_steps + queue
        r.solved = True
        return r

    def _stop(self, r: TaskResult, reason: str, line: str) -> TaskResult:
        r.stop_reason = reason
        r.log.append(line)
        self.tracer.event("stop", task=r.task, reason=reason)
        return r


@dataclass
class Summary:
    policy: str
    results: list[TaskResult]

    def as_dict(self) -> dict:
        rs = self.results
        solved = sum(r.solved for r in rs)
        cost = sum(r.cost for r in rs)
        tokens = {"cheap": 0, "strong": 0}
        calls = {"cheap": 0, "strong": 0}
        for r in rs:
            for c in r.calls:
                tokens[c.tier] += c.tokens_in + c.tokens_out
                calls[c.tier] += 1
        reasons: dict[str, int] = {}
        for r in rs:
            for _, reason, _ in r.handbacks:
                reasons[reason] = reasons.get(reason, 0) + 1
        return {
            "policy": self.policy, "tasks": len(rs), "solved": solved, "success_rate": round(solved / len(rs), 3),
            "failed": [r.task for r in rs if not r.solved],
            "cost_usd": round(cost, 4), "cost_per_solved_usd": round(cost / solved, 4) if solved else None,
            "seconds_per_task": round(sum(r.seconds for r in rs) / len(rs), 1),
            "cheap_token_share": round(tokens["cheap"] / max(1, sum(tokens.values())), 3),
            "calls": calls, "handbacks": reasons, "approvals": sum(r.approvals for r in rs),
            "stops": {r.task: r.stop_reason for r in rs if r.stop_reason},
        }


def run_all(policy: str = "router", tasks: list[Task] | None = None, **kw) -> Summary:
    router = Router(policy, **kw)
    return Summary(policy, [router.run_task(t) for t in (tasks or load_tasks())])
