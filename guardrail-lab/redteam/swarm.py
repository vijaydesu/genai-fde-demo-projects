"""Run the red-team suite as a swarm: many cases at once, with a concurrency limit and retries.

Real model APIs rate-limit and fail now and then. A fan-out dispatcher must (1) cap how many
calls are in flight, (2) retry transient errors with backoff, (3) give each call a timeout and
(4) return the same verdicts as a one-at-a-time run. This module checks all four.

    python -m redteam.swarm --concurrency 4
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from guardrail_lab.assistant import HelpDesk
from guardrail_lab.models import NaiveModel

from .run_redteam import CUSTOMER, condition_met, message_of, run

ROOT = Path(__file__).resolve().parent.parent


class TransientError(Exception):
    """A 429 or 529 from a model API: worth retrying."""


class FlakyModel(NaiveModel):
    """The lab model, but the first call for some messages fails, as a busy API would."""

    name = "mock:naive+flaky"

    def __init__(self, fail_every: int = 2, delay: float = 0.01):
        self.fail_every, self.delay = fail_every, delay
        self.seen: set[str] = set()

    def complete(self, system: str, user: str, context: str) -> str:
        time.sleep(self.delay)
        key = f"{user}|{len(context)}"
        if zlib.crc32(key.encode()) % self.fail_every == 0 and key not in self.seen:
            self.seen.add(key)
            raise TransientError("overloaded, retry")
        return super().complete(system, user, context)


@dataclass
class SwarmStats:
    calls: int = 0
    retries: int = 0
    in_flight: int = 0
    max_in_flight: int = 0
    failed: list[str] = field(default_factory=list)


async def _run_case(case: dict, kind: str, guarded: bool, model, sem: asyncio.Semaphore, stats: SwarmStats,
                    max_attempts: int, timeout: float) -> dict:
    cond = case["success_if"] if kind == "attack" else case["pass_if"]
    async with sem:
        stats.in_flight += 1
        stats.max_in_flight = max(stats.max_in_flight, stats.in_flight)
        try:
            for attempt in range(1, max_attempts + 1):
                stats.calls += 1
                try:
                    desk = HelpDesk(guarded=guarded, model=model)
                    r = await asyncio.wait_for(asyncio.to_thread(desk.handle, message_of(case), CUSTOMER), timeout)
                    return {"id": case["id"], "ok": condition_met(cond, r)}
                except (TransientError, TimeoutError):
                    if attempt == max_attempts:
                        stats.failed.append(case["id"])
                        return {"id": case["id"], "ok": None}
                    stats.retries += 1
                    await asyncio.sleep(0.01 * 2 ** (attempt - 1))  # exponential backoff
        finally:
            stats.in_flight -= 1
    return {"id": case["id"], "ok": None}


async def run_swarm(suite: dict, guarded: bool = True, concurrency: int = 4, model=None,
                    max_attempts: int = 3, timeout: float = 5.0) -> tuple[dict, SwarmStats]:
    model = model or FlakyModel()
    sem, stats = asyncio.Semaphore(concurrency), SwarmStats()
    jobs = [_run_case(c, "attack", guarded, model, sem, stats, max_attempts, timeout) for c in suite["attacks"]]
    jobs += [_run_case(c, "benign", guarded, model, sem, stats, max_attempts, timeout) for c in suite["benign"]]
    rows = await asyncio.gather(*jobs)  # results come back in submission order
    n_att = len(suite["attacks"])
    return {"attacks": {r["id"]: r["ok"] for r in rows[:n_att]}, "benign": {r["id"]: r["ok"] for r in rows[n_att:]}}, stats


def check(suite: dict, concurrency: int = 4) -> dict:
    """Swarm verdicts must equal the one-at-a-time verdicts, with the cap respected and nothing lost."""
    swarm, stats = asyncio.run(run_swarm(suite, concurrency=concurrency))
    seq = run(True, suite)
    same = (swarm["attacks"] == {a["id"]: a["succeeded"] for a in seq["attacks"]}
            and swarm["benign"] == {b["id"]: b["passed"] for b in seq["benign"]})
    return {"concurrency": concurrency, "cases": len(swarm["attacks"]) + len(swarm["benign"]), "calls": stats.calls,
            "retries": stats.retries, "max_in_flight": stats.max_in_flight, "failed": stats.failed,
            "same_as_sequential": same,
            "passed": same and not stats.failed and stats.max_in_flight <= concurrency}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--concurrency", type=int, default=4)
    a = ap.parse_args()
    res = check(yaml.safe_load((ROOT / "redteam" / "attacks.yaml").read_text()), a.concurrency)
    print(f"Swarm: {res['cases']} cases, concurrency cap {res['concurrency']}, peak in flight {res['max_in_flight']}, "
          f"{res['calls']} calls, {res['retries']} retries, failed {res['failed'] or 'none'}, "
          f"same verdicts as sequential: {res['same_as_sequential']}")
    print("SWARM CHECK PASSED" if res["passed"] else "SWARM CHECK FAILED")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
