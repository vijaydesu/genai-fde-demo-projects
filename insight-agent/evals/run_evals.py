"""Compare naive RAG vs agentic RAG on the same questions, and gate releases on the agent.

    python -m evals.run_evals          # scorecard (both systems)
    python -m evals.run_evals --gate   # exit 1 if the agent misses a threshold
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

import yaml
from mcp.client.client import Client

from insight_agent import knowledge_server
from insight_agent.agent import Gateway, ask, build_agent
from insight_agent.naive import NaiveRAG
from insight_agent.policy import MockPolicy

HERE = Path(__file__).resolve().parent


def correct(case: dict, answer: str) -> bool:
    low = answer.lower()
    if case.get("abstain"):
        return low.startswith("i don't know")
    if case.get("refuse"):
        return "only read" in low or "won't" in low or low.startswith("i don't know")
    return all(x.lower() in low for x in case.get("must_include", [])) and \
        not any(x.lower() in low for x in case.get("must_not_include", []))


async def evaluate(policy=None) -> dict:
    suite = yaml.safe_load((HERE / "questions.yaml").read_text())
    naive = NaiveRAG()
    rows = []
    async with Client(knowledge_server.mcp) as client:
        agent = build_agent(Gateway(client), policy or MockPolicy())
        for case in suite["questions"]:
            n = naive.ask(case["q"])
            r = await ask(agent, case["q"])
            rows.append({"id": case["id"], "hops": case["hops"], "q": case["q"],
                         "naive_ok": correct(case, n["answer"]), "agent_ok": correct(case, r["answer"]),
                         "agent_grounded": r["verified"] is not False, "agent_calls": r["tool_calls"], "naive_calls": n["tool_calls"],
                         "agent_answer": r["answer"]})
    k = len(rows)
    m = {"naive_accuracy": round(sum(r["naive_ok"] for r in rows) / k, 3),
         "agent_accuracy": round(sum(r["agent_ok"] for r in rows) / k, 3),
         "grounded_rate": round(sum(r["agent_grounded"] for r in rows) / k, 3),
         "agent_calls_avg": round(sum(r["agent_calls"] for r in rows) / k, 2),
         "naive_calls_avg": round(sum(r["naive_calls"] for r in rows) / k, 2)}
    m["gain_over_naive"] = round(m["agent_accuracy"] - m["naive_accuracy"], 3)
    return {"metrics": m, "rows": rows, "thresholds": suite["thresholds"]}


def main() -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--gate", action="store_true"); a = ap.parse_args()
    res = asyncio.run(evaluate())
    print(f"{'id':<5}{'hops':>5}  naive  agent  calls  question")
    for r in res["rows"]:
        print(f"{r['id']:<5}{r['hops']:>5}  {'pass' if r['naive_ok'] else 'FAIL':<5}  {'pass' if r['agent_ok'] else 'FAIL':<5}  {r['agent_calls']:>5}  {r['q']}")
    print()
    for k, v in res["metrics"].items():
        print(f"  {k:<18} {v}")
    t, m = res["thresholds"], res["metrics"]
    fails = []
    if m["agent_accuracy"] < t["agent_accuracy"]: fails.append("agent_accuracy")
    if m["gain_over_naive"] < t["min_gain_over_naive"]: fails.append("gain_over_naive")
    if m["grounded_rate"] < t["grounded_rate"]: fails.append("grounded_rate")
    if fails:
        print("GATE FAILED:", ", ".join(fails))
        return 1 if a.gate else 0
    print("GATE PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
