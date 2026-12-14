"""The typed contract between planner and executor.

The planner may only use tools from a closed set, and a plan with an unknown field is refused,
so a bad plan fails loudly at the boundary instead of half-running.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Tool = Literal["read_file", "edit_file", "write_doc", "run_tests", "run_cmd", "call_api", "open_pr", "deploy"]
Reason = Literal["check_failed_twice", "unexpected_tool_result", "open_design_choice"]


class PlanStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^s\d+(\.[a-z]+)*$")
    tool: Tool
    does: str = Field(min_length=3)
    executor: Literal["cheap", "strong"] = "cheap"
    decision: str | None = None          # set by the planner when it settles an open choice


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str
    steps: list[PlanStep] = Field(min_length=1)


class HandBack(BaseModel):
    """What the executor sends back instead of guessing."""
    model_config = ConfigDict(extra="forbid")
    step_id: str
    reason: Reason
    detail: str = ""
    options: list[str] = []
