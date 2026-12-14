"""Approval tiers from a policy file. Routing a step to a cheaper model never lowers its tier."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Literal

import yaml

DATA = Path(__file__).resolve().parent.parent / "data"
TierName = Literal["auto", "ask", "deny"]


class ApprovalPolicy:
    def __init__(self, path: Path = DATA / "approvals.yaml"):
        raw = yaml.safe_load(path.read_text())
        self.tier = {tool: tier for tier, tools in raw.items() for tool in tools}

    def tier_of(self, tool: str) -> TierName:
        return self.tier.get(tool, "ask")          # unknown tools ask a human


Approver = Callable[[str, str, str], bool]          # (task_id, step_id, tool) -> approved?


def approve_all(task_id: str, step_id: str, tool: str) -> bool:
    return True
