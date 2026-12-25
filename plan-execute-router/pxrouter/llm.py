"""Optional: Claude as the planner, returning the same typed Plan and revisions.

    export ANTHROPIC_API_KEY=...            # uv sync --extra llm
    uv run python -m pxrouter.run --planner claude --explain t09

The executor and the checks stay simulated, so this shows how a real planner's plans and
revisions differ from the offline rules. A plan that fails validation raises instead of running.
The offline tests drive it with a fake SDK (no key in CI).
"""
from __future__ import annotations

import json
import os

from .plan import HandBack, Plan, PlanStep
from .tasks import Task

PLAN_SYSTEM = """You plan coding tasks for a cheaper executor model. Return only JSON:
{"task_id": "...", "steps": [{"id": "s1", "tool": "...", "does": "..."}]}
Tools: read_file, edit_file, write_doc, run_tests, run_cmd, call_api, open_pr, deploy.
Use one step per checkable unit of work, keep the step ids and tools of the outline you are given,
and never add fields."""

REVISE_SYSTEM = """A cheaper executor handed a step back. Return only a JSON list of replacement steps,
using the same fields as before plus optional "executor": "strong" and "decision": "<chosen option>".
check_failed_twice: split the step into two smaller steps with ids <id>.a and <id>.b, or keep it and
set executor to strong. unexpected_tool_result: one step with id <id>.adapt that reshapes the result.
open_design_choice: keep the step and set decision to one of the options."""


class ClaudePlanner:
    name = "claude"

    def __init__(self, model: str | None = None):
        import anthropic

        self.client = anthropic.Anthropic()
        self.model = model or os.getenv("PLANNER_MODEL", "claude-opus-5-6")

    def _ask(self, system: str, content: str) -> str:
        # Thinking is always on for this model and counts toward max_tokens, so leave room for it.
        resp = self.client.messages.create(model=self.model, max_tokens=16000, output_config={"effort": "medium"}, system=system,
                                           messages=[{"role": "user", "content": content}])
        if resp.stop_reason in ("max_tokens", "refusal"):      # no usable answer: fail loudly, don't parse half a reply
            raise RuntimeError(f"Claude stopped early: {resp.stop_reason}")
        return "".join(b.text for b in resp.content if b.type == "text").strip().removeprefix("```json").removesuffix("```")

    def plan(self, task: Task) -> Plan:
        outline = [{"id": s.id, "tool": s.tool, "does": s.does} for s in task.steps]
        raw = self._ask(PLAN_SYSTEM, f"Task {task.id}: {task.title}\nOutline: {json.dumps(outline)}")
        return Plan.model_validate_json(raw)

    def revise(self, task: Task, step: PlanStep, hb: HandBack) -> tuple[list[PlanStep], str]:
        raw = self._ask(REVISE_SYSTEM, f"Task: {task.title}\nStep: {step.model_dump_json()}\nHand-back: {hb.model_dump_json()}")
        steps = [PlanStep.model_validate(s) for s in json.loads(raw)]
        return steps, f"revised {step.id} into {', '.join(s.id for s in steps)}"
