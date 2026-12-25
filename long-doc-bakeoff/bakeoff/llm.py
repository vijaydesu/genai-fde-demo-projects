"""Optional: let Claude drive the navigator through the same three MCP tools.

    export ANTHROPIC_API_KEY=...            # uv sync --extra llm
    uv run python -m bakeoff.run --system claude "What were finance costs in FY2025?"

Claude sees only the tool results, never embeddings or the whole file. The same Gateway enforces
the allowlist and the tool budget. The offline tests drive it with a fake SDK (no key in CI).
"""
from __future__ import annotations

import json
import os

from .navigator import Gateway

SYSTEM = """You answer questions about one long annual report using three tools:
outline() for headings and line ranges, search(term, start, end) for lines containing a term,
and read_lines(start, end) to read a span. Read the table caption and header before quoting a
number, because units and years live there. Answer in one sentence with the value, its unit and
the page as (p. N). If the report does not contain the answer, reply exactly: Not found in the report."""

TOOLS = [
    {"name": "outline", "description": "Headings with first and last line numbers.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "search", "description": "Lines containing a term (case-insensitive), optionally within start..end.",
     "input_schema": {"type": "object", "properties": {"term": {"type": "string"}, "start": {"type": "integer"}, "end": {"type": "integer"}},
                      "required": ["term"]}},
    {"name": "read_lines", "description": "Numbered lines start..end, at most 60.",
     "input_schema": {"type": "object", "properties": {"start": {"type": "integer"}, "end": {"type": "integer"}}, "required": ["start", "end"]}},
]


class ClaudeNavigator:
    def __init__(self, model: str | None = None):
        import anthropic

        self.client = anthropic.Anthropic()
        self.model = model or os.getenv("LLM_MODEL", "claude-sonnet-5-6")

    async def ask(self, gw: Gateway, question: str) -> str:
        messages: list[dict] = [{"role": "user", "content": question}]
        while True:
            # Thinking is always on for this model and counts toward max_tokens, so leave room for it. History is append-only
            # (thinking blocks included): editing an earlier turn is an error on Claude 5.6.
            resp = self.client.messages.create(model=self.model, max_tokens=8000, output_config={"effort": "medium"}, system=SYSTEM,
                                               tools=TOOLS, messages=messages)
            if resp.stop_reason in ("max_tokens", "refusal"):      # no usable answer: fail loudly, don't parse half a reply
                raise RuntimeError(f"Claude stopped early: {resp.stop_reason}")
            messages.append({"role": "assistant", "content": resp.content})
            uses = [b for b in resp.content if b.type == "tool_use"]
            if resp.stop_reason != "tool_use" or not uses:
                return "".join(b.text for b in resp.content if b.type == "text").strip()
            results = []
            for u in uses:
                try:
                    out = await gw.call(u.name, **u.input)
                except (PermissionError, RuntimeError) as e:
                    out = {"error": str(e)}
                results.append({"type": "tool_result", "tool_use_id": u.id, "content": json.dumps(out)})
            messages.append({"role": "user", "content": results})
