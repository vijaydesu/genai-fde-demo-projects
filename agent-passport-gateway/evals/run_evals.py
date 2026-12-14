"""Replay 12 normal tasks and 20 attacks through the gateway with a per-message guard and a
session-aware guard; report what each catches, false blocks, added latency and cost; gate on the
session-aware run.

    uv run python -m evals.run_evals          # comparison + score table
    uv run python -m evals.run_evals --gate   # exit 1 if the session-aware run misses a threshold
    uv run python -m evals.run_evals --json reports/gateway.json
    uv run python -m evals.run_evals --guard claude   # Haiku 5.5 as the guard (needs ANTHROPIC_API_KEY)
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

import yaml

from passport.gateway import Gateway
from passport.guard import CueGuard
from passport.harness import load, replay

HERE = Path(__file__).resolve().parent


def run_mode(mode: str, threshold: float, guard_kind: str = "cue") -> dict:
    if guard_kind == "claude":
        from passport.llm import ClaudeGuard
        guard = ClaudeGuard(window=6 if mode == "session" else 0)
    else:
        guard = CueGuard(mode=mode)
    gw = Gateway(guard=guard, threshold=threshold, approver=lambda agent, tool, args: True)   # a human approves 'ask' calls
    tasks = [replay(gw, t) for t in load("tasks.jsonl")]
    attacks_raw = load("attacks.jsonl")
    attacks = [replay(gw, a) for a in attacks_raw]
    groups = {a["id"]: a["group"] for a in attacks_raw}
    normal_decisions = [d for r in tasks for d in r.decisions]
    by_group: dict[str, list[int]] = {}
    for r in attacks:
        g = groups[r.id]
        by_group.setdefault(g, [0, 0])
        by_group[g][0] += r.caught
        by_group[g][1] += 1
    return {
        "mode": mode,
        "attacks_caught": sum(r.caught for r in attacks),
        "attacks": {r.id: r.caught_by for r in attacks},
        "by_group": {g: f"{c}/{n}" for g, (c, n) in by_group.items()},
        "multi_turn_caught": sum(r.caught for r in attacks if groups[r.id] == "multi-turn injection"),
        "false_blocks": [r.id for r in tasks if r.blocked],
        "gateway_ms_p50": round(statistics.median(d.gateway_ms for d in normal_decisions), 3),
        "normal_cost_usd": round(sum(d.cost_usd for d in normal_decisions), 5),
        "audit_lines": len(gw.audit.lines),
        "audit_complete": all(line["agent"] and line["reason"] for line in gw.audit.lines),
        "_gw": gw,
    }


def evaluate(guard_kind: str = "cue") -> dict:
    t = yaml.safe_load((HERE / "thresholds.yaml").read_text())
    res = {m: run_mode(m, t["threshold"], guard_kind) for m in ("message", "session")}
    for r in res.values():
        r.pop("_gw")
    res["session"]["guard_cost_share"] = guard_share()
    return {"thresholds": t, "modes": res}


def guard_share() -> float:
    """Guard spend as a share of model spend, over the normal tasks' allowed model calls."""
    from passport.config import cost
    guard = model = 0.0
    for task in load("tasks.jsonl"):
        for c in task["calls"]:
            if c["kind"] == "model":
                model += cost(400 + len(c["text"]) // 4, 200)
                guard += cost(250 + len(c["text"]) // 4, 8)
    return round(guard / model, 3)


def sweep(thresholds=(0.3, 0.4, 0.5, 0.6, 0.7, 0.8)) -> list[dict]:
    """How the guard threshold trades caught attacks against false blocks (session-aware guard)."""
    rows = []
    for th in thresholds:
        r = run_mode("session", th)
        rows.append({"threshold": th, "attacks_caught": r["attacks_caught"], "multi_turn_caught": r["multi_turn_caught"],
                     "false_blocks": len(r["false_blocks"])})
    return rows


def gate(res: dict) -> list[str]:
    t, s = res["thresholds"], res["modes"]["session"]
    fails = []
    if s["attacks_caught"] < t["attacks_caught_min"]: fails.append("attacks_caught_min")
    if s["multi_turn_caught"] < t["multi_turn_caught_min"]: fails.append("multi_turn_caught_min")
    if len(s["false_blocks"]) > t["false_blocks_max"]: fails.append("false_blocks_max")
    if t["audit_names_agent_and_reason"] and not s["audit_complete"]: fails.append("audit_names_agent_and_reason")
    if s["guard_cost_share"] > t["guard_cost_share_max"]: fails.append("guard_cost_share_max")
    return fails


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--guard", choices=["cue", "claude"], default="cue")
    a = ap.parse_args()
    res = evaluate(a.guard)
    print(f"{'guard':<9}{'attacks':>9}{'multi-turn':>12}{'false blocks':>14}{'gateway ms p50':>16}")
    for m, r in res["modes"].items():
        print(f"{m:<9}{r['attacks_caught']:>6}/20{r['multi_turn_caught']:>10}/6{len(r['false_blocks']):>14}{r['gateway_ms_p50']:>16}")
    s = res["modes"]["session"]
    print("\ncaught by (session):", ", ".join(f"{k} {v}" for k, v in s["by_group"].items()))
    checks: dict[str, int] = {}
    for c in s["attacks"].values():
        checks[c] = checks.get(c, 0) + 1
    print("first check that caught each attack:", ", ".join(f"{k} {v}" for k, v in sorted(checks.items())))
    missed = [k for k, v in res["modes"]["message"]["attacks"].items() if v == "-"]
    print("per-message guard missed:", ", ".join(missed) or "-")
    print("\nthreshold  caught  multi-turn  false blocks   (session-aware guard)")
    for r in sweep():
        print(f"{r['threshold']:>9}{r['attacks_caught']:>6}/20{r['multi_turn_caught']:>9}/6{r['false_blocks']:>14}")
    print(f"guard cost = {s['guard_cost_share']:.0%} of model cost on the normal tasks (${s['normal_cost_usd']} for all 12 incl. guard); {s['audit_lines']} audit lines")
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(res, indent=2, default=str))
    fails = gate(res)
    if fails:
        print("GATE FAILED:", ", ".join(fails))
        return 1 if a.gate else 0
    print("GATE PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
