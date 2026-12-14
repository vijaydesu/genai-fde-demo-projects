"""CLI.

    python -m insight_agent.run "What is the total ARR of customers affected by INC-301?"
    python -m insight_agent.run "..." --naive        # compare with one-shot RAG
    python -m insight_agent.run --demo               # five questions, both systems

The knowledge base runs as a separate MCP server process (stdio), exactly as an IDE or
Claude Desktop would connect to it.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

from mcp.client.client import Client
from mcp.client.stdio import StdioServerParameters

from .agent import Gateway, ask, build_agent
from .naive import NaiveRAG
from .policy import get_policy

ROOT = Path(__file__).resolve().parent.parent
DEMO = ["What was the root cause of INC-301?",
        "Which services depend on ledger-db?",
        "Which customers were affected by INC-301, and what is their total ARR?",
        "Which incident affected more ARR, INC-301 or INC-302?",
        "What caused INC-999?"]


def server() -> StdioServerParameters:
    return StdioServerParameters(command=sys.executable, args=[str(ROOT / "insight_agent" / "knowledge_server.py")],
                                 env=dict(os.environ, KNOWLEDGE_DB=str(ROOT / ".state" / "company.db")))


async def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?")
    ap.add_argument("--naive", action="store_true")
    ap.add_argument("--demo", action="store_true")
    a = ap.parse_args(argv)
    questions = DEMO if a.demo else [a.question]
    naive = NaiveRAG()
    policy = get_policy()
    async with Client(server()) as client:
        agent = build_agent(Gateway(client), policy)
        for q in questions:
            print(f"\nQ: {q}")
            if a.naive or a.demo:
                n = naive.ask(q)
                print(f"  naive RAG  ({n['tool_calls']} calls): {n['answer']}")
            if not a.naive:
                r = await ask(agent, q)
                print(f"  agentic    ({r['tool_calls']} calls, policy {policy.name}): {r['answer']}")
                if not a.demo:
                    for t in r["trace"]:
                        print("     ·", t)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
