"""Run a memory policy over the workload: probe -> choose -> act on memory -> agent -> learn -> write.

Each pass starts with an empty memory store (one working week); the controller's score table
carries over between passes, so later passes show what it learned.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from .agent import BASE_TOKENS, MockAgent, Outcome
from .features import probe
from .store import Fact, MemoryStore, Run
from .tasks import Task, load_tasks
from .text import expand, terms

TOP_K = 3
TOKEN_PENALTY = 0.5        # reward = success - TOKEN_PENALTY * extra_tokens / 1000
PRICE_PER_MTOK = 4.00      # USD per million input tokens (Claude Opus 5.6 list price, Dec 2026)
# Memory operations that need a small model call of their own (rewrite the query, consolidate entries).
OP_TOKENS = {"skip": 0, "retrieve": 0, "requery": 40, "reuse": 0, "merge": 120}


class Policy(Protocol):
    name: str

    def choose(self, state_key: str) -> str: ...
    def update(self, state_key: str, action: str, reward: float) -> None: ...


def act(action: str, store: MemoryStore, task: Task) -> list[Fact | Run]:
    """Run one memory operation and return what goes into the agent's context."""
    raw_q = terms(task.q)
    if action == "skip":
        return []
    if action == "retrieve":
        return [f for f, _ in store.search(raw_q, TOP_K)]
    if action == "requery":
        return [f for f, _ in store.search(expand(raw_q), TOP_K)]
    if action == "reuse":
        run = store.run_for(task.signature)
        return [run] if run else []
    if action == "merge":
        store.merge()
        return [f for f, _ in store.search(expand(raw_q), TOP_K)]
    raise ValueError(f"unknown action {action!r}")


def reward(o: Outcome, task: Task) -> float:
    """Success, minus the tokens the memory choice added over doing the task with no memory.
    Measuring extra tokens (not total) keeps long and short tasks on one scale, and a reused run
    that saves steps earns a bonus."""
    extra = o.input_tokens - BASE_TOKENS * task.steps
    return float(o.success) - TOKEN_PENALTY * extra / 1000


@dataclass
class PassResult:
    policy: str
    pass_no: int
    tasks: int = 0
    solved: int = 0
    input_tokens: int = 0
    memory_tokens: int = 0
    actions: dict[str, int] = field(default_factory=dict)
    failed: list[str] = field(default_factory=list)

    @property
    def success_rate(self) -> float:
        return round(self.solved / self.tasks, 3)

    @property
    def tokens_per_task(self) -> int:
        return round(self.input_tokens / self.tasks)

    @property
    def cost_per_solved(self) -> float:
        return round(self.input_tokens * PRICE_PER_MTOK / 1e6 / max(self.solved, 1), 5)

    def summary(self) -> dict:
        return {"policy": self.policy, "pass": self.pass_no, "success_rate": self.success_rate, "tokens_per_task": self.tokens_per_task,
                "memory_tokens": self.memory_tokens, "cost_per_solved_usd": self.cost_per_solved, "actions": self.actions, "failed": self.failed}


def run_pass(policy: Policy, tasks: list[Task], pass_no: int = 1, agent=None, trace: Path | None = None) -> PassResult:
    agent = agent or MockAgent()
    store, truth = MemoryStore(), {}
    res = PassResult(policy.name, pass_no)
    rows = []
    for task in tasks:
        state = probe(store, task)
        action = policy.choose(state.key)
        context = act(action, store, task)
        out = agent.run(task, context, dict(truth))
        out.input_tokens += OP_TOKENS[action]
        r = reward(out, task)
        policy.update(state.key, action, r)
        if out.success and task.signature:
            used = {k: truth[k] for k in task.needs}
            store.store_run(task.signature, f"Run {task.signature}: {task.q} Used " + "; ".join(f"{k}={v}" for k, v in used.items()) + ".", used)
        for w in task.writes:
            store.store(w.key, w.value, w.text)
            truth[w.key] = w.value
        res.tasks += 1
        res.solved += out.success
        res.input_tokens += out.input_tokens
        res.memory_tokens += out.memory_tokens * out.steps
        res.actions[action] = res.actions.get(action, 0) + 1
        if not out.success:
            res.failed.append(task.id)
        rows.append({"pass": pass_no, "task": task.id, "kind": task.kind, "state": state.key, "action": action,
                     "context_items": len(context), "memory_tokens": out.memory_tokens, "steps": out.steps,
                     "input_tokens": out.input_tokens, "success": out.success, "reward": round(r, 3)})
    if trace:
        trace.parent.mkdir(parents=True, exist_ok=True)
        with trace.open("a", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row) + "\n")
    return res


def run(policy: Policy, passes: int, agent=None, trace: Path | None = None, tasks: list[Task] | None = None) -> list[PassResult]:
    tasks = tasks or load_tasks()
    return [run_pass(policy, tasks, p, agent, trace) for p in range(1, passes + 1)]

