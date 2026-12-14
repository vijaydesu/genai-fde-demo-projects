"""The planner: writes a typed plan once and revises only the steps that are left.

`OfflinePlanner` follows fixed revision rules so runs are reproducible. `pxrouter.llm.ClaudePlanner`
asks Claude for the same typed objects.

Revision rules for each hand-back reason:
* check_failed_twice: split the step into two smaller ones the executor can check separately,
  or, if it can't be split, give that one step to the strong model;
* unexpected_tool_result: replace the step with an adapter step that reshapes the result;
* open_design_choice: settle the choice from the project's conventions and send the step back.
"""
from __future__ import annotations

from .plan import HandBack, Plan, PlanStep
from .tasks import Task


class OfflinePlanner:
    name = "offline"

    def plan(self, task: Task) -> Plan:
        return Plan(task_id=task.id, steps=[PlanStep(id=s.id, tool=s.tool, does=s.does) for s in task.steps])

    def revise(self, task: Task, step: PlanStep, hb: HandBack) -> tuple[list[PlanStep], str]:
        truth = task.step(step.id)
        if hb.reason == "check_failed_twice":
            if truth is not None and truth.splittable:
                parts = [PlanStep(id=f"{step.id}.a", tool=step.tool, does=f"{step.does} (part 1: the core change)"),
                         PlanStep(id=f"{step.id}.b", tool=step.tool, does=f"{step.does} (part 2: wire it in)")]
                return parts, f"split {step.id} into two steps"
            return [step.model_copy(update={"executor": "strong"})], f"strong model runs {step.id}"
        if hb.reason == "unexpected_tool_result":
            return [PlanStep(id=f"{step.id}.adapt", tool=step.tool, does=f"{step.does}, then reshape the result")], "added an adapter"
        if hb.reason == "open_design_choice":
            choice = truth.answer if truth is not None and truth.answer else hb.options[0]
            return [step.model_copy(update={"decision": choice})], f"settled {choice}"
        raise ValueError(hb.reason)
