"""Dollar budgets per agent run, counted from token usage, with warnings at 85% and 95%."""
from __future__ import annotations

from dataclasses import dataclass, field

WARN_AT = (0.85, 0.95)


@dataclass
class Ledger:
    limit: float
    spent: float = 0.0
    warned: set[float] = field(default_factory=set)

    def allows(self, estimate: float) -> bool:
        return self.spent + estimate <= self.limit

    def charge(self, amount: float) -> str | None:
        """Add a cost; return a warning the first time a threshold is crossed."""
        self.spent += amount
        for level in WARN_AT:
            if self.spent >= level * self.limit and level not in self.warned:
                self.warned.add(level)
                return f"budget {int(level * 100)}% used (${self.spent:.4f} of ${self.limit:.2f})"
        return None
