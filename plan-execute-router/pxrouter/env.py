"""A simulated repository: runs one plan step on one model tier and reports what the check says.

The rules are the behaviors that matter for routing:
* a cheap model fails a hard step's check every time; the strong model passes it;
* a flaky check fails once and then passes, whoever runs it;
* a surprising tool result and an open design choice are flagged by the cheap executor
  (prompted to hand back rather than guess); the strong model adapts or decides on its own,
  which costs it a second call for a surprise;
* a step the planner rewrote (split, adapted, decided) is ordinary work for either tier.
"""
from __future__ import annotations

from dataclasses import dataclass

from .plan import HandBack, PlanStep
from .tasks import Task


@dataclass
class Result:
    passed: bool
    flag: HandBack | None = None
    note: str = ""


def execute(task: Task, step: PlanStep, tier: str, attempt: int) -> Result:
    truth = task.step(step.id)
    rewritten = "." in step.id            # a split or adapter step the planner wrote
    if truth is None or rewritten or truth.trap is None:
        return Result(True)
    if truth.trap == "flaky":
        return Result(attempt > 1, note="" if attempt > 1 else "flaky check failed")
    if truth.trap == "hard":
        if tier == "strong":
            return Result(True)
        return Result(False, note="check failed")
    if truth.trap == "surprise":
        if tier == "strong":
            return Result(attempt > 1, note="" if attempt > 1 else f"got {truth.got}; adapting")
        return Result(False, HandBack(step_id=step.id, reason="unexpected_tool_result", detail=f"got {truth.got}"))
    if truth.trap == "choice":
        if tier == "strong" or step.decision == truth.answer:
            return Result(True, note=f"chose {truth.answer}")
        if step.decision is not None:
            return Result(False, note=f"chose {step.decision}, review rejected it")
        return Result(False, HandBack(step_id=step.id, reason="open_design_choice",
                                      detail="options: " + " | ".join(truth.options), options=truth.options))
    raise ValueError(truth.trap)
