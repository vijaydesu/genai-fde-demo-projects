"""The Claude adapter, checked offline with a fake SDK: it leaves room for thinking (always on in
Claude 5.6, and counted toward max_tokens), reads text blocks by type and refuses a truncated reply."""
import asyncio
import sys
from types import SimpleNamespace as NS

import pytest

from bakeoff.llm import ClaudeNavigator


def fake_sdk(monkeypatch, text, stop="end_turn"):
    calls: list[dict] = []

    def create(**kw):
        calls.append(kw)
        content = [NS(type="thinking", thinking=""), NS(type="text", text=text)]
        return NS(content=content, stop_reason=stop, usage=NS(input_tokens=10, output_tokens=5))

    monkeypatch.setitem(sys.modules, "anthropic", NS(Anthropic=lambda: NS(messages=NS(create=create))))
    return calls


def check_request(kw, model):
    assert kw["model"] == model and kw["max_tokens"] >= 2000 and kw["output_config"]["effort"] in ("low", "medium")
    assert not {"temperature", "top_p", "top_k", "tool_choice", "thinking"} & set(kw)      # rejected or unsafe on 5.6


def test_history_is_append_only_and_keeps_thinking_blocks(monkeypatch):
    seen = []
    replies = [NS(stop_reason="tool_use", content=[NS(type="thinking", thinking=""), NS(type="tool_use", id="t1", name="outline", input={})]),
               NS(stop_reason="end_turn", content=[NS(type="thinking", thinking=""), NS(type="text", text="12.4 million (p. 3)")])]

    def create(**kw):
        seen.append(list(kw["messages"]))
        check_request(kw, "claude-sonnet-5-6")
        return replies[len(seen) - 1]

    async def call(name, **args):
        return {"tool": name}

    monkeypatch.setitem(sys.modules, "anthropic", NS(Anthropic=lambda: NS(messages=NS(create=create))))
    assert asyncio.run(ClaudeNavigator().ask(NS(call=call), "q")) == "12.4 million (p. 3)"
    assert seen[1][:1] == seen[0] and seen[1][1]["content"] is replies[0].content


def test_truncated_reply_raises(monkeypatch):
    fake_sdk(monkeypatch, "", stop="max_tokens")
    with pytest.raises(RuntimeError, match="max_tokens"):
        asyncio.run(ClaudeNavigator().ask(NS(), "q"))
