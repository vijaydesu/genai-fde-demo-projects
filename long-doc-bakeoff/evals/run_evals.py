"""Run all four systems on the golden set, print a leaderboard, and gate releases on the navigator.

    uv run python -m evals.run_evals          # leaderboard + per-question table
    uv run python -m evals.run_evals --gate   # exit 1 if the navigator misses a threshold
    uv run python -m evals.run_evals --json reports/bakeoff.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
from pathlib import Path

import yaml

from bakeoff.doc import load
from bakeoff.reader import Answer
from bakeoff.systems import NavigatorSystem, baselines, connect

HERE = Path(__file__).resolve().parent
NAV = "agentic-navigator"


def correct(case: dict, ans: Answer) -> bool:
    if case.get("abstain"):
        return ans.abstained
    return (not ans.abstained) and all(x in ans.text for x in case["must_include"])


def page_ok(case: dict, ans: Answer) -> bool:
    return case.get("abstain", False) or ans.page == case.get("page")


def mcnemar_p(a: list[bool], b: list[bool]) -> float:
    """Exact two-sided McNemar test on paired right/wrong outcomes."""
    n01 = sum(1 for x, y in zip(a, b, strict=True) if x and not y)
    n10 = sum(1 for x, y in zip(a, b, strict=True) if y and not x)
    n = n01 + n10
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(n01, n10) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


async def evaluate() -> dict:
    suite = yaml.safe_load((HERE / "golden.yaml").read_text())
    doc = load()
    rows: list[dict] = []
    async with connect() as client:
        systems = [*baselines(doc), NavigatorSystem(client, doc)]
        for case in suite["questions"]:
            row = {"id": case["id"], "kind": case["kind"], "q": case["q"]}
            for s in systems:
                r = await s.ask(case["q"])
                row[s.name] = {"ok": correct(case, r.answer), "page_ok": page_ok(case, r.answer), "answer": r.answer.text,
                               "tokens": r.context_tokens, "calls": r.tool_calls, "ms": round(r.ms, 2)}
            rows.append(row)
    names = [s.name for s in systems]
    k = len(rows)
    board = {}
    for s in names:
        oks = [r[s]["ok"] for r in rows]
        board[s] = {"accuracy": round(sum(oks) / k, 3),
                    "page_accuracy": round(sum(r[s]["page_ok"] and r[s]["ok"] for r in rows) / k, 3),
                    "context_tokens_avg": round(sum(r[s]["tokens"] for r in rows) / k),
                    "tool_calls_max": max(r[s]["calls"] for r in rows),
                    "ms_avg": round(sum(r[s]["ms"] for r in rows) / k, 2),
                    "p_vs_navigator": None if s == NAV else round(mcnemar_p([r[NAV]["ok"] for r in rows], oks), 4)}
    return {"board": board, "rows": rows, "thresholds": suite["thresholds"], "systems": names}


def gate(res: dict) -> list[str]:
    t, nav, bm = res["thresholds"], res["board"][NAV], res["board"]["bm25-pages"]
    fails = []
    if nav["accuracy"] < t["navigator_accuracy"]: fails.append("navigator_accuracy")
    if nav["page_accuracy"] < t["navigator_page_accuracy"]: fails.append("navigator_page_accuracy")
    if t["navigator_not_worse_than_bm25"] and nav["accuracy"] < bm["accuracy"]: fails.append("navigator_not_worse_than_bm25")
    if nav["tool_calls_max"] > t["max_tool_calls"]: fails.append("max_tool_calls")
    return fails


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args()
    res = asyncio.run(evaluate())
    short = {"bm25-pages": "bm25", "chunk-embed": "embed", "hybrid-rerank": "hybrid", NAV: "nav"}
    print(f"{'id':<5}{'kind':<8}" + "".join(f"{short[s]:>8}" for s in res["systems"]) + "  question")
    for r in res["rows"]:
        print(f"{r['id']:<5}{r['kind']:<8}" + "".join(f"{('pass' if r[s]['ok'] else 'FAIL'):>8}" for s in res["systems"]) + f"  {r['q']}")
    print(f"\n{'system':<19}{'accuracy':>9}{'page_acc':>9}{'ctx_tok':>9}{'calls':>7}{'ms':>8}{'p_vs_nav':>10}")
    for s, m in res["board"].items():
        p = "-" if m["p_vs_navigator"] is None else f"{m['p_vs_navigator']:.4f}"
        print(f"{s:<19}{m['accuracy']:>9}{m['page_accuracy']:>9}{m['context_tokens_avg']:>9}{m['tool_calls_max']:>7}{m['ms_avg']:>8}{p:>10}")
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
