"""The workload: 12 coding tasks with the traps a cheap executor meets in real repositories.

`trap` is ground truth for the simulated environment only. The planner and executor never see it;
they find out the way a real agent does, from a failing check or a surprising tool result.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .plan import Tool

DATA = Path(__file__).resolve().parent.parent / "data"


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    tool: Tool
    does: str
    trap: Literal["hard", "surprise", "choice", "flaky"] | None = None
    splittable: bool = False      # hard steps: can the planner break it into two easier steps?
    got: str = ""                 # surprise: what the tool returned instead of what the plan expected
    options: list[str] = []       # choice: the open design options
    answer: str = ""              # choice: the option the project's conventions call for


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    title: str
    steps: list[Step]

    def step(self, step_id: str) -> Step | None:
        root = step_id.split(".")[0]
        return next((s for s in self.steps if s.id == root), None)


def load_tasks(path: Path = DATA / "tasks.jsonl") -> list[Task]:
    return [Task.model_validate(json.loads(line)) for line in path.read_text().splitlines() if line.strip()]
