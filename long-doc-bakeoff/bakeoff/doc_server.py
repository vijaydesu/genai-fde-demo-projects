"""MCP server that lets an agent read the report the way a person would. No embeddings.

    uv run python bakeoff/doc_server.py        # stdio; any MCP client can connect

Tools:
  outline()                      headings with their line ranges
  search(term, start, end)       lines containing the term (case-insensitive), with page numbers
  read_lines(start, end)         numbered lines, at most MAX_READ per call
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # allow running as a script

from mcp.server.mcpserver import MCPServer  # noqa: E402

from bakeoff.doc import load  # noqa: E402

MAX_HITS = 20
MAX_READ = 60

mcp = MCPServer("report-reader", instructions="Navigate one long report: read the outline, search for terms, then read line ranges.")


@mcp.tool()
def outline() -> dict:
    """Headings of the report with their first and last line numbers."""
    doc = load()
    return {"lines": len(doc), "headings": [{"level": h.level, "title": h.title, "start": h.start, "end": h.end} for h in doc.outline]}


@mcp.tool()
def search(term: str, start: int = 1, end: int = 0) -> dict:
    """Lines between start and end (0 = last line) that contain the term, case-insensitive. At most 20 hits."""
    doc = load()
    end = end or len(doc)
    needle = term.lower().strip()
    if not needle:
        return {"term": term, "total": 0, "hits": []}
    found = [n for n in range(max(1, start), min(end, len(doc)) + 1) if needle in doc.line(n).lower()]
    return {"term": term, "total": len(found),
            "hits": [{"line": n, "page": doc.page(n), "text": doc.line(n)[:160]} for n in found[:MAX_HITS]]}


@mcp.tool()
def read_lines(start: int, end: int) -> dict:
    """Return numbered lines start..end (inclusive), capped at 60 lines per call."""
    doc = load()
    start = max(1, start)
    end = min(len(doc), end, start + MAX_READ - 1)
    return {"start": start, "end": end, "lines": [{"n": n, "page": doc.page(n), "text": doc.line(n)} for n in range(start, end + 1)]}


if __name__ == "__main__":
    mcp.run()
