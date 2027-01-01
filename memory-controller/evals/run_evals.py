"""Compare no memory, fixed top-3 retrieval and the learned controller; gate releases on the controller.

    uv run python -m evals.run_evals          # per-pass table + comparison
    uv run python -m evals.run_evals --gate   # exit 1 if the controller misses a threshold
    uv run python -m evals.run_evals --json reports/memory.json

Also runs the evidence-linked memory comparison (no memory, insights only, trace-linked) on the
12 ops tasks and gates on its regression rate, and the fix-credit comparison (first success, confirmed,
head-to-head), which gates on how often an edit that did nothing would be remembered as a fix.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from memctl import evidence, fixes
from memctl.controller import FixedTopK, NoMemory, UCBController
from memctl.runner import run

HERE = Path(__file__).resolve().parent


def evaluate() -> dict:
    t = yaml.safe_load((HERE / "thresholds.yaml").read_text())
    ctl = UCBController()
    passes = {"no-memory": run(NoMemory(), 1), "fixed-top3": run(FixedTopK(), 1), "controller": run(ctl, t["passes"])}
    final = {name: rs[-1].summary() for name, rs in passes.items()}
    return {"thresholds": t, "final": final, "controller_passes": [r.summary() for r in passes["controller"]],
            "learned": {s: ctl.best(s) for s in sorted(ctl.table)}, "table": json.loads(ctl.dump()),
            "evidence": evidence.evaluate(), "fixes": fixes.evaluate()}


def gate(res: dict) -> list[str]:
    t, c, top = res["thresholds"], res["final"]["controller"], res["final"]["fixed-top3"]
    fails = []
    if c["success_rate"] < t["controller_success_min"]: fails.append("controller_success_min")
    if t["controller_not_worse_than_top3"] and c["success_rate"] < top["success_rate"]: fails.append("controller_not_worse_than_top3")
    if c["tokens_per_task"] > t["token_ratio_vs_top3_max"] * top["tokens_per_task"]: fails.append("token_ratio_vs_top3_max")
    if t["cost_per_solved_below_top3"] and c["cost_per_solved_usd"] >= top["cost_per_solved_usd"]: fails.append("cost_per_solved_below_top3")
    for state, action in t["learned_actions"].items():
        if res["learned"].get(state) != action: fails.append(f"learned[{state}]")
    e, et = res["evidence"]["policies"], t["evidence"]
    tl, io, nm = e["trace-linked"], e["insights-only"], e["no-memory"]
    if tl["success_rate"] < et["trace_linked_success_min"]: fails.append("evidence.trace_linked_success_min")
    if tl["regression"] > et["trace_linked_regression_max"]: fails.append("evidence.trace_linked_regression_max")
    if et["regression_below_insights_only"] and tl["regression"] >= io["regression"]: fails.append("evidence.regression_below_insights_only")
    if et["not_worse_than_no_memory"] and tl["success_rate"] < nm["success_rate"]: fails.append("evidence.not_worse_than_no_memory")
    if et["used_insights_linked"] and not tl["used_insights_linked"]: fails.append("evidence.used_insights_linked")
    f, ft = res["fixes"]["policies"], t["fixes"]
    if f["confirmed"]["false_credit"] > ft["confirmed_false_credit_max"]: fails.append("fixes.confirmed_false_credit_max")
    if f["confirmed"]["real_found"] < ft["confirmed_real_found_min"]: fails.append("fixes.confirmed_real_found_min")
    if f["confirmed"]["runs_per_fix"] > ft["confirmed_runs_per_fix_max"]: fails.append("fixes.confirmed_runs_per_fix_max")
    return fails


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    res = evaluate()
    print("Controller, pass by pass (score table carries over; memory resets each pass)")
    print(f"{'pass':>4} {'success':>8} {'tok/task':>9} {'$/solved':>9}  failed")
    for p in res["controller_passes"]:
        print(f"{p['pass']:>4} {p['success_rate']:>8} {p['tokens_per_task']:>9} {p['cost_per_solved_usd']:>9}  {','.join(p['failed']) or '-'}")
    print(f"\n{'policy':<12}{'success':>9}{'tok/task':>10}{'mem_tok':>9}{'$/solved':>10}")
    for name, m in res["final"].items():
        print(f"{name:<12}{m['success_rate']:>9}{m['tokens_per_task']:>10}{m['memory_tokens']:>9}{m['cost_per_solved_usd']:>10}")
    print("\nlearned:", ", ".join(f"{s} -> {a}" for s, a in res["learned"].items()))
    print("\nEvidence-linked memory, 12 ops tasks (gain and regression are against no memory)")
    evidence.print_report(res["evidence"])
    print("\nRetest before credit, 24 harness edits (an apparent fix: one failure, then one pass after the edit)")
    fixes.print_report(res["fixes"])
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
