"""Retest a fix before memory gives it credit.

An agent fails a task, someone edits its prompt or tools, and the next run passes. Did the edit fix it,
or would the old version have passed on a second try? Writing "this edit works" into memory after one
success stores luck as a lesson. Three ways to decide:

    first-success   credit the edit as soon as one run passes
    confirmed       the old version must fail every one of 3 runs, and the edit must pass 2 in a row
    head-to-head    6 runs of each version; credit the edit if it passes at least 3 more

The confirmed rule follows the per-task credit rule of EviMap (arXiv 2612.48915, 30 Dec 2026). The paper
also scores an edit's overall gain across many tasks; `expected_pass_rate` is the baseline it uses for that.

    uv run python -m memctl.fixes

The cases in data/harness_fixes.jsonl carry their true pass rates, which is what lets this file count
false credit. With a real agent you never see those rates, only the runs.
"""
from __future__ import annotations

import json
import random
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DATA = Path(__file__).resolve().parent.parent / "data"
PARENT_RUNS, EDIT_RUNS = 3, 2          # confirmed: runs of the old version, runs of the edit
H2H_RUNS, H2H_MARGIN = 6, 3            # head-to-head: runs per side, extra passes needed
POLICIES = ("first-success", "confirmed", "head-to-head")
Credit = Literal["fix", "regression", "unconfirmed"]
Run = Callable[[], bool]               # runs one version of the agent once; True if the task passed


class FixCase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    kind: Literal["real", "partial", "lucky", "harmful"]
    edit: str
    before: float = Field(ge=0, le=1)  # true pass rate of the old version
    after: float = Field(ge=0, le=1)   # true pass rate with the edit

    @property
    def helps(self) -> bool:
        return self.after > self.before


def load_cases() -> list[FixCase]:
    return [FixCase(**json.loads(x)) for x in (DATA / "harness_fixes.jsonl").read_text().splitlines() if x.strip()]


def expected_pass_rate(passes: int, runs: int) -> float:
    """Posterior mean under the Jeffreys prior: 0 of 2 passes is an estimate of 1/6, not proof of 0."""
    if not 0 <= passes <= runs:
        raise ValueError("passes must be between 0 and runs")
    return (passes + 0.5) / (runs + 1)


def credit(before: Sequence[bool], after: Sequence[bool]) -> Credit:
    """Credit a change only if the old version always did one thing and the edit always does the other."""
    if len(before) < 2 or len(after) < 2 or len(set(before)) > 1 or len(set(after)) > 1 or before[0] == after[0]:
        return "unconfirmed"
    return "fix" if after[0] else "regression"


def judge(policy: str, old: Run, new: Run) -> tuple[bool, int] | None:
    """(credited, agent runs spent) for one edit, or None if the task never looked broken and then fixed."""
    before, after = [old()], [new()]
    if before[0] or not after[0]:
        return None                    # not an apparent fix, so there is nothing to credit
    if policy == "first-success":
        return True, 2
    if policy == "confirmed":          # stop at the first run that breaks the pattern
        while len(after) < EDIT_RUNS and all(after):
            after.append(new())
        while len(before) < PARENT_RUNS and all(after) and not any(before):
            before.append(old())
        ok = len(before) == PARENT_RUNS and credit(before, after) == "fix"
        return ok, len(before) + len(after)
    if policy == "head-to-head":       # fresh runs only: the pair that raised the question doesn't count
        gain = sum(new() for _ in range(H2H_RUNS)) - sum(old() for _ in range(H2H_RUNS))
        return gain >= H2H_MARGIN, 2 + 2 * H2H_RUNS
    raise ValueError(f"unknown policy {policy!r}")


def simulated(pass_rate: float, rng: random.Random) -> Run:
    return lambda: rng.random() < pass_rate


def evaluate(trials: int = 500, seed: int = 7) -> dict:
    """Replay every case `trials` times per policy and count what each policy would write to memory."""
    out = {}
    for policy in POLICIES:
        rng = random.Random(seed)
        seen = runs = 0
        credited = {k: 0 for k in ("real", "partial", "lucky", "harmful")}
        apparent = dict(credited)
        for c in load_cases():
            for _ in range(trials):
                r = judge(policy, simulated(c.before, rng), simulated(c.after, rng))
                if r is None:
                    continue
                seen, runs = seen + 1, runs + r[1]
                apparent[c.kind] += 1
                credited[c.kind] += r[0]
        total = sum(credited.values())
        out[policy] = {"apparent_fixes": seen, "credited": total,
                       "false_credit": round((credited["lucky"] + credited["harmful"]) / total, 3) if total else 0.0,
                       "real_found": round(credited["real"] / apparent["real"], 3),
                       "partial_found": round(credited["partial"] / apparent["partial"], 3),
                       "runs_per_fix": round(runs / seen, 2)}
    return {"cases": len(load_cases()), "trials": trials, "policies": out}


def print_report(res: dict) -> None:
    print(f"{'policy':<15}{'false credit':>13}{'real found':>12}{'partial found':>15}{'runs/fix':>10}")
    for name, m in res["policies"].items():
        print(f"{name:<15}{m['false_credit']:>13}{m['real_found']:>12}{m['partial_found']:>15}{m['runs_per_fix']:>10}")


if __name__ == "__main__":
    print_report(evaluate())
