"""Decision cascade: a small decision model answers first, a larger model only when it is unsure.

A decision model (TypeSafe AI's Jev, NVIDIA's open-weight Nemotron 3.5 Decision, Dec 2026) does not write
text: it returns a probability for each allowed option. That makes the cheap first pass easy to gate:

    small.choose() --confidence >= threshold--> accept          (most traffic, about 1/100 of the cost)
                   --confidence <  threshold--> large.choose()  (hard or ambiguous messages)
                                                --still "unclear"--> hand to a person

The cascade is only as good as the small model's confidence, so `calibration()` measures it
(expected calibration error and Brier score) and `sweep()` shows accuracy, escalations and cost at each
threshold. A confidently wrong answer is never escalated: that is what the calibration numbers warn about.

Offline, `MockDecider` is the small model and `CarefulDecider` (extra rules for negation, "tell me when"
and refund-status phrasing) stands in for the larger one. Both are built so the comparison is meaningful,
not to estimate real accuracy.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .decisions import Decision, MockDecider, ProductQuery


class CarefulDecider(MockDecider):
    """Offline stand-in for a larger, slower, more careful model: the keyword scorer plus phrase rules."""

    name = "mock:careful-rules"

    def choose(self, text: str, options: dict[str, list[str]], temperature: float = 0.6) -> Decision:
        low = text.lower()
        rules = [
            (r"\b(tell|let) me (know )?when\b|\bback in stock\b|\bnotify\b|\bprice drops?\b|\brestock\b", "watch_item"),
            (r"\b(is|has|where is) my refund\b|\brefund\b.*\bon its way\b", "order_status"),
            (r"\binstead of (a )?return\b|\b(don't|do not|not) add\b", "product_search"),
        ]
        for pattern, route in rules:
            if route in options and re.search(pattern, low):
                return Decision(route, 0.97, {route: 0.97})
        return super().choose(text, options, temperature)


@dataclass
class CascadeStats:
    small: int = 0
    escalated: int = 0
    to_human: int = 0
    log: list[dict] = field(default_factory=list)


class Cascade:
    """Same interface as a decider (`choose`, `extract_query`), so the supervisor can use it as-is."""

    def __init__(self, small, large, threshold: float = 0.8):
        self.small, self.large, self.threshold = small, large, threshold
        self.stats = CascadeStats()
        self.name = f"cascade({small.name} -> {large.name} below {threshold})"

    def choose(self, text: str, options: dict[str, list[str]], temperature: float = 0.6) -> Decision:
        first = self.small.choose(text, options, temperature)
        if first.value != "unclear" and first.confidence >= self.threshold:
            self.stats.small += 1
            self.stats.log.append({"text": text, "by": "small", "value": first.value, "confidence": first.confidence})
            return first
        self.stats.escalated += 1
        second = self.large.choose(text, options, temperature)
        if second.value == "unclear":
            self.stats.to_human += 1
        self.stats.log.append({"text": text, "by": "large", "value": second.value, "confidence": second.confidence,
                               "small_said": first.value, "small_confidence": first.confidence})
        return second

    def extract_query(self, text: str) -> ProductQuery:
        return self.small.extract_query(text)


def calibration(pairs: list[tuple[float, bool]], bins: int = 5) -> dict:
    """Expected calibration error and Brier score for (confidence, was_correct) pairs."""
    n = len(pairs)
    brier = sum((c - float(ok)) ** 2 for c, ok in pairs) / n
    ece = 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        group = [(c, ok) for c, ok in pairs if lo <= c < hi or (b == bins - 1 and c == 1.0)]
        if group:
            conf = sum(c for c, _ in group) / len(group)
            acc = sum(ok for _, ok in group) / len(group)
            ece += len(group) / n * abs(conf - acc)
    confident_wrong = sum(1 for c, ok in pairs if c >= 0.9 and not ok)
    return {"ece": round(ece, 3), "brier": round(brier, 3), "confident_wrong": confident_wrong}


def run(decider, labels: list[dict], options: dict[str, list[str]]) -> list[dict]:
    out = []
    for row in labels:
        d = decider.choose(row["text"], options)
        out.append({"id": row["id"], "gold": row["route"], "value": d.value, "confidence": d.confidence,
                    "correct": d.value == row["route"]})
    return out


def sweep(small, large, labels, options, thresholds, cost_small: float, cost_large: float) -> list[dict]:
    """Accuracy, escalation rate and cost per correct decision for each threshold, plus small-only and large-only."""
    rows = []
    for name, t in [("small-only", None), *[(f"cascade@{t}", t) for t in thresholds], ("large-only", None)]:
        if name == "small-only":
            res, cost, esc = run(small, labels, options), cost_small * len(labels), 0
        elif name == "large-only":
            res, cost, esc = run(large, labels, options), cost_large * len(labels), len(labels)
        else:
            c = Cascade(small, large, t)
            res = run(c, labels, options)
            esc = c.stats.escalated
            cost = cost_small * len(labels) + cost_large * esc
        correct = sum(r["correct"] for r in res)
        rows.append({"policy": name, "threshold": t, "accuracy": round(correct / len(labels), 3),
                     "escalation_rate": round(esc / len(labels), 3), "cost": round(cost, 6),
                     "cost_per_correct": round(cost / correct, 7) if correct else None})
    return rows
