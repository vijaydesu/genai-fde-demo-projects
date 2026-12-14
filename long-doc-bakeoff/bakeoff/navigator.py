"""Embedding-free navigator agent: outline -> search -> read -> answer, over MCP.

    outline ─► pick section ─► search terms in section ─┬─ hit ─► read lines ─► header visible? ─┬─ yes ─► read ─► answer
                                                        │                                         └─ no ──► read further up
                                                        └─ no hit ─► widen to whole report and search again

The policy here is deterministic so tests and evals run offline. `llm.ClaudeNavigator` uses the
same three MCP tools with Claude choosing every call.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from .doc import load
from .reader import Answer, Context, _sentence_hits, read
from .text import terms

ALLOWED_TOOLS = {"outline", "search", "read_lines"}
MAX_TOOL_CALLS = 8
READ_BACK = 40   # lines to read above a hit so the caption and header come with it


class Gateway:
    """Allowlist + budget + call log in front of the MCP client."""

    def __init__(self, client, budget: int = MAX_TOOL_CALLS):
        self.client, self.budget = client, budget
        self.calls: list[dict] = []

    async def call(self, tool: str, **args) -> dict:
        if tool not in ALLOWED_TOOLS:
            raise PermissionError(f"tool {tool!r} not allowed")
        if len(self.calls) >= self.budget:
            raise RuntimeError("tool budget exhausted")
        res = await self.client.call_tool(tool, args)
        text = "".join(getattr(c, "text", "") for c in res.content)
        self.calls.append({"tool": tool, "args": args})
        return json.loads(text) if text else {}


@dataclass
class Run:
    answer: Answer
    spans: list[tuple[int, int]]
    tool_calls: int
    trace: list[str] = field(default_factory=list)


async def navigate(gw: Gateway, question: str) -> Run:
    trace: list[str] = []
    q = terms(question)
    qs = set(q)

    # 1. outline: choose the most specific section whose title shares the most question terms
    out = await gw.call("outline")
    best, best_key = None, (0, 0)
    for h in out["headings"]:
        hits = len(qs & set(terms(h["title"])))
        key = (hits, h["level"])
        if hits and key > best_key:
            best, best_key = h, key
    lo, hi = (best["start"], best["end"]) if best else (1, out["lines"])
    trace.append(f"outline: {len(out['headings'])} headings -> section {best['title']!r} lines {lo}-{hi}" if best
                 else "outline: no heading matches -> whole report")

    # 2. search the remaining terms inside the section; score lines by how many terms they contain
    rest = [t for t in dict.fromkeys(q) if not best or t not in set(terms(best["title"]))] or q
    score: dict[int, float] = {}
    for widen in (False, True):
        a, b = (1, out["lines"]) if widen else (lo, hi)
        # inside the chosen section, the section's own words no longer tell lines apart
        look_for = qs if widen or not best else set(rest)
        for t in rest[:3]:
            if len(gw.calls) >= gw.budget - 2:
                break
            res = await gw.call("search", term=t, start=a, end=b)
            trace.append(f"search {t!r} in {a}-{b}: {res['total']} hits")
            for h in res["hits"]:   # read each snippet: how many question terms does the whole line carry?
                score[h["line"]] = _sentence_hits(look_for, h["text"]) + (0.5 if h["text"].startswith("| ") else 0)
        if score:
            break
        trace.append("no hits in section -> widen to whole report")
    if not score:
        return Run(read(question, Context(load(), [])), [], len(gw.calls), trace)
    hit = max(score, key=lambda n: (score[n], -n))
    trace.append(f"best hit: line {hit} ({score[hit]:g} question terms)")

    # 3. read from just above the hit (caption and header) down to the hit; read further up if needed
    start = max(lo if best else 1, hit - READ_BACK)
    page = await gw.call("read_lines", start=start, end=hit + 2)
    got = page["lines"]
    if not any(x["text"].startswith(("| Line item", "#", "**Table")) for x in got) and start > 1 and len(gw.calls) < gw.budget:
        more = await gw.call("read_lines", start=max(1, start - READ_BACK), end=start - 1)
        got = more["lines"] + got
        trace.append(f"read_lines {more['start']}-{more['end']} (header not found yet)")
    span = (got[0]["n"], got[-1]["n"])
    trace.append(f"read_lines {span[0]}-{span[1]}")
    ans = read(question, Context(load(), [span]))
    trace.append(f"answer: {ans.text}")
    return Run(ans, [span], len(gw.calls), trace)
