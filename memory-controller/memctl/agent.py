"""The agent that does each task, given whatever memory the controller put in its context.

MockAgent is deterministic so tests and evals run offline. Its rules mirror how a real model
behaves with memory:
  * a needed fact must be in context with exactly one value, and it must be the current value;
    two values for one key (an un-merged update) make it stop and fail, like a careful model would;
  * a reused run of the same task template lets it finish in one step instead of several;
  * every step re-sends the base prompt plus all memory in context, so tokens add up per step.
"""
from __future__ import annotations

from dataclasses import dataclass

from .store import Fact, Run
from .tasks import Task

BASE_TOKENS = 280  # system prompt + task + tool definitions, per step


@dataclass
class Outcome:
    success: bool
    steps: int
    input_tokens: int
    memory_tokens: int  # memory tokens per step
    answer: str


def context_tokens(context: list[Fact | Run]) -> int:
    return sum(item.tokens for item in context)


class MockAgent:
    name = "mock"

    def run(self, task: Task, context: list[Fact | Run], truth: dict[str, str]) -> Outcome:
        mem = context_tokens(context)
        run = next((c for c in context if isinstance(c, Run) and c.signature == task.signature), None)
        if run and all(run.facts.get(k) == truth.get(k) for k in task.needs):
            return Outcome(True, 1, BASE_TOKENS + mem, mem, f"Reused run '{run.signature}'.")
        known: dict[str, set[str]] = {}
        for c in context:
            if isinstance(c, Fact):
                known.setdefault(c.key, set()).add(c.value)
        ok = all(known.get(k) == {truth.get(k)} for k in task.needs)
        steps = task.steps
        answer = "; ".join(f"{k} = {truth[k]}" for k in task.needs) if ok else ("Done." if not task.needs else "I could not find a single current value.")
        return Outcome(ok, steps, steps * (BASE_TOKENS + mem), mem, answer)
