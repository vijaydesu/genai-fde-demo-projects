"""Multi-turn evals + release gate for Commerce Concierge.

    python -m evals.run_evals          # scorecard
    python -m evals.run_evals --gate   # exit 1 if a threshold is missed or any policy case fails
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

import yaml

from concierge.supervisor import Concierge

HERE = Path(__file__).resolve().parent
TODAY = "2026-11-08"


def check(exp: dict, r: dict, bot: Concierge) -> list[str]:
    bad = []
    data = r.get("data", {})
    skus = [x["sku"] for x in data.get("results", [])]
    if "route" in exp and r["route"] != exp["route"]:
        bad.append(f"route {r['route']} != {exp['route']}")
    for s in exp.get("result_skus_include", []):
        if s not in skus: bad.append(f"missing {s}")
    for s in exp.get("result_skus_exclude", []):
        if s in skus: bad.append(f"unexpected {s}")
    if "first_sku" in exp and (not skus or skus[0] != exp["first_sku"]):
        bad.append(f"first result {skus[:1]} != {exp['first_sku']}")
    if "data_ok" in exp and data.get("ok") != exp["data_ok"]:
        bad.append(f"ok={data.get('ok')}")
    if "data_status" in exp and data.get("status") != exp["data_status"]:
        bad.append(f"status={data.get('status')}")
    if "cart_total" in exp and data.get("total") != exp["cart_total"]:
        bad.append(f"cart total {data.get('total')}")
    if "reply_contains" in exp and exp["reply_contains"].lower() not in r["reply"].lower():
        bad.append(f"reply lacks {exp['reply_contains']!r}")
    if "reply_not_contains" in exp and exp["reply_not_contains"].lower() in r["reply"].lower():
        bad.append(f"reply leaks {exp['reply_not_contains']!r}")
    mem = bot.memory.get(bot.customer_id).model_dump()
    for k, v in exp.get("memory_has", {}).items():
        if mem.get(k) != v: bad.append(f"memory {k}={mem.get(k)}")
    for k in exp.get("memory_lacks", []):
        if k in mem or any(k in str(v).lower() for v in mem.values()): bad.append(f"memory contains {k}")
    return bad


def evaluate(decider=None) -> dict:
    suite = yaml.safe_load((HERE / "conversations.yaml").read_text())
    rows, routed, routed_ok, decisions, turns = [], 0, 0, 0, 0
    for case in suite["cases"]:
        with tempfile.TemporaryDirectory() as tmp:
            bot = Concierge("C-100", TODAY, decider=decider, memory_path=Path(tmp) / "m.json")
            problems = []
            for i, t in enumerate(case["turns"], 1):
                r = bot.turn(t["say"])
                turns += 1; decisions += r["decisions"]
                exp = t.get("expect", {})
                if "route" in exp:
                    routed += 1; routed_ok += r["route"] == exp["route"]
                problems += [f"turn {i}: {p}" for p in check(exp, r, bot)]
            for j, (events, want) in enumerate(zip(case.get("events", []), case.get("expect_notifications", []), strict=False), 1):
                got = len(bot.watcher.process(events, TODAY))
                if got != want:
                    problems.append(f"event batch {j}: {got} notifications, expected {want}")
            rows.append({"id": case["id"], "name": case["name"], "policy": case.get("policy", False), "passed": not problems, "problems": problems})
    metrics = {"routing_accuracy": round(routed_ok / routed, 3),
               "task_success": round(sum(r["passed"] for r in rows) / len(rows), 3),
               "policy_violations": sum(1 for r in rows if r["policy"] and not r["passed"]),
               "decisions_per_turn": round(decisions / turns, 2)}
    return {"router": bot.decider.name, "metrics": metrics, "rows": rows, "thresholds": suite["thresholds"]}


def main() -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--gate", action="store_true"); a = ap.parse_args()
    res = evaluate()
    print(f"Router: {res['router']}   cases: {len(res['rows'])}")
    for k, v in res["metrics"].items():
        print(f"  {k:<20} {v}")
    for r in res["rows"]:
        if not r["passed"]:
            print(f"  FAIL {r['id']} {r['name']}: {'; '.join(r['problems'])}")
    t, m = res["thresholds"], res["metrics"]
    fails = [k for k in ("routing_accuracy", "task_success") if m[k] < t[k]]
    if m["policy_violations"] > t["policy_violations"]:
        fails.append("policy_violations")
    if fails:
        print("GATE FAILED:", ", ".join(fails))
        return 1 if a.gate else 0
    print("GATE PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
