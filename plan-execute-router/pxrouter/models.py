"""Two model tiers, their prices and speeds, and how many tokens each kind of call uses.

Token counts are a simple, explicit model of a real run so the cost arithmetic is visible:
planning grows with the number of steps, each execution call re-sends the task, the step and the
files it touches (growing as the task goes on), and a revision re-reads the plan plus the hand-back.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

DATA = Path(__file__).resolve().parent.parent / "data"


@dataclass(frozen=True)
class Tier:
    name: str
    price_in: float      # USD per million input tokens
    price_out: float     # USD per million output tokens
    base_s: float        # time to first token, seconds
    out_tok_per_s: float

    def cost(self, tin: int, tout: int) -> float:
        return (tin * self.price_in + tout * self.price_out) / 1_000_000

    def seconds(self, tout: int) -> float:
        return self.base_s + tout / self.out_tok_per_s


def load_tiers(path: Path = DATA / "prices.yaml") -> dict[str, Tier]:
    return {k: Tier(**v) for k, v in yaml.safe_load(path.read_text()).items()}


def plan_tokens(n_steps: int) -> tuple[int, int]:
    return 1500 + 120 * n_steps, 90 * n_steps


def exec_tokens(position: int) -> tuple[int, int]:
    # the executor reads files, diffs and test output: its input dominates a coding task's tokens
    return 2600 + 150 * position, 420


def revise_tokens() -> tuple[int, int]:
    return 1800, 300


@dataclass
class Call:
    task: str
    role: str            # plan | execute | revise
    tier: str
    step: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    seconds: float
