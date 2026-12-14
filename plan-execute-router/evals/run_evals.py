"""Compare strong-only, cheap-only and the router; gate releases on the router.

    uv run python -m evals.run_evals          # comparison table
    uv run python -m evals.run_evals --gate   # exit 1 if the router misses a threshold
    uv run python -m evals.run_evals --json reports/router.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from pxrouter.router import POLICIES, run_all

HERE = Path(__file__).resolve().parent


def evaluate() -> dict:
    t = yaml.safe_load((HERE / "thresholds.yaml").read_text())
    res = {p: run_all(p, cap=t["handback_cap"]).as_dict() for p in POLICIES}
    return {"thresholds": t, "policies": res}


def gate(res: dict) -> list[str]:
    t, p = res["thresholds"], res["policies"]
    r, s, c = p["router"], p["strong-only"], p["cheap-only"]
    fails = []
    if r["solved"] < s["solved"] - t["max_tasks_behind_strong"]: fails.append("max_tasks_behind_strong")
    if r["cost_per_solved_usd"] > t["cost_per_solved_ratio_max"] * s["cost_per_solved_usd"]: fails.append("cost_per_solved_ratio_max")
    if r["seconds_per_task"] > t["seconds_ratio_max"] * s["seconds_per_task"]: fails.append("seconds_ratio_max")
    if r["cheap_token_share"] < t["cheap_token_share_min"]: fails.append("cheap_token_share_min")
    if any(reason not in ("handback_cap", "approval_denied") for reason in r["stops"].values()): fails.append("router_stops_only_at_cap")
    if c["solved"] > t["cheap_only_max_solved"]: fails.append("cheap_only_max_solved")
    return fails


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    res = evaluate()
    print(f"{'policy':<12}{'solved':>8}{'$/solved':>10}{'s/task':>8}{'cheap tok':>10}{'calls s/c':>11}  hand-backs")
    for name, m in res["policies"].items():
        calls = f"{m['calls']['strong']}/{m['calls']['cheap']}"
        hbs = ", ".join(f"{k} {v}" for k, v in m["handbacks"].items()) or "-"
        print(f"{name:<12}{m['solved']:>5}/12{m['cost_per_solved_usd']:>10}{m['seconds_per_task']:>8}{m['cheap_token_share']:>10}{calls:>11}  {hbs}")
    r, s = res["policies"]["router"], res["policies"]["strong-only"]
    print(f"\nrouter vs strong-only: {r['cost_per_solved_usd'] / s['cost_per_solved_usd']:.0%} of the cost per solved task, "
          f"{r['seconds_per_task'] / s['seconds_per_task']:.0%} of the time; stopped: {r['stops'] or '-'}")
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(res, indent=2))
    fails = gate(res)
    if fails:
        print("GATE FAILED:", ", ".join(fails))
        return 1 if a.gate else 0
    print("GATE PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
