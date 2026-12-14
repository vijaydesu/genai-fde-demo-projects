"""The workload: 32 helpdesk tasks for a platform team, loaded from data/tasks.jsonl."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DATA = Path(__file__).resolve().parent.parent / "data"

Kind = Literal["teach", "update", "simple", "recall", "paraphrase", "procedure", "repeat"]


class Write(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    value: str
    text: str


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    kind: Kind
    q: str
    needs: list[str] = Field(default_factory=list)   # fact keys the answer depends on
    writes: list[Write] = Field(default_factory=list)  # what the agent observes while doing the task
    signature: str | None = None                    # task template, for reusing a past successful run
    steps: int = 1                                  # agent steps needed without a reusable run


def load_tasks(path: Path = DATA / "tasks.jsonl") -> list[Task]:
    return [Task(**json.loads(line)) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
