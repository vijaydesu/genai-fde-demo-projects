"""Memory policies: two fixed baselines and the learned controller.

The controller is a contextual bandit: a score table per (state, action) with UCB exploration,
updated from each task's outcome. No extra model calls, no change to the model or the store.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

ACTIONS = ("skip", "retrieve", "requery", "reuse", "merge")


class NoMemory:
    name = "no-memory"

    def choose(self, state_key: str) -> str:
        return "skip"

    def update(self, state_key: str, action: str, reward: float) -> None:
        pass


class FixedTopK:
    """Retrieve the top 3 memories for every task: the usual default."""
    name = "fixed-top3"

    def choose(self, state_key: str) -> str:
        return "retrieve"

    def update(self, state_key: str, action: str, reward: float) -> None:
        pass


@dataclass
class Cell:
    n: int = 0
    mean: float = 0.0


@dataclass
class UCBController:
    """UCB1 per state. Untried actions go first, in ACTIONS order (cheapest first)."""
    c: float = 0.1
    name: str = "controller"
    table: dict[str, dict[str, Cell]] = field(default_factory=dict)

    def _row(self, state_key: str) -> dict[str, Cell]:
        return self.table.setdefault(state_key, {a: Cell() for a in ACTIONS})

    def choose(self, state_key: str) -> str:
        row = self._row(state_key)
        for a in ACTIONS:
            if row[a].n == 0:
                return a
        total = sum(cell.n for cell in row.values())
        return max(ACTIONS, key=lambda a: row[a].mean + self.c * math.sqrt(math.log(total) / row[a].n))

    def best(self, state_key: str) -> str:
        row = self._row(state_key)
        return max(ACTIONS, key=lambda a: (row[a].n > 0, row[a].mean))

    def update(self, state_key: str, action: str, reward: float) -> None:
        cell = self._row(state_key)[action]
        cell.n += 1
        cell.mean += (reward - cell.mean) / cell.n

    def dump(self) -> str:
        """One line per state: action -> [times tried, mean reward]."""
        rows = [f"  {json.dumps(s)}: " + json.dumps({a: [c.n, round(c.mean, 3)] for a, c in row.items()}) for s, row in sorted(self.table.items())]
        return "{\n" + ",\n".join(rows) + "\n}"
