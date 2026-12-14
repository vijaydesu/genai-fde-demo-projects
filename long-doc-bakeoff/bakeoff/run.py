"""Ask one question with one system (or all four) and see how each found its context.

    uv run python -m bakeoff.run "What were finance costs in FY2025?"
    uv run python -m bakeoff.run --system navigator "How much was spent on the Riverside treatment plant upgrade in FY2025?"
    uv run python -m bakeoff.run --system navigator --stdio "..."   # MCP server as a real subprocess
    uv run python -m bakeoff.run --system claude "..."      # needs ANTHROPIC_API_KEY and uv sync --extra llm
"""
from __future__ import annotations

import argparse
import asyncio

from .doc import load
from .navigator import Gateway
from .systems import NavigatorSystem, baselines, connect


async def main(question: str, system: str, stdio: bool = False) -> None:
    async with connect(stdio) as client:
        if system == "claude":
            from .llm import ClaudeNavigator

            gw = Gateway(client)
            print(await ClaudeNavigator().ask(gw, question))
            print(f"   · {len(gw.calls)} tool calls: " + ", ".join(c["tool"] for c in gw.calls))
            return
        systems = [*baselines(), NavigatorSystem(client, load())]
        for s in systems:
            if system in ("all", s.name, s.name.split("-")[0], "navigator" if s.name == "agentic-navigator" else ""):
                r = await s.ask(question)
                print(f"== {s.name}  ({r.context_tokens} context tokens, {r.tool_calls} tool calls)")
                for t in r.trace:
                    print("   ·", t)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--system", default="all", help="all | bm25 | chunk | hybrid | navigator | claude")
    ap.add_argument("--stdio", action="store_true", help="run the MCP document server as a separate process")
    a = ap.parse_args()
    asyncio.run(main(a.question, a.system, a.stdio))
