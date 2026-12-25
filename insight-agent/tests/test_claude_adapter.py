"""The Claude adapter, checked offline with a fake SDK: it leaves room for thinking (always on in
Claude 5.6, and counted toward max_tokens), reads text blocks by type and refuses a truncated reply."""
import sys
from types import SimpleNamespace as NS

import pytest

from insight_agent.policy import ClaudePolicy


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


def test_next_step_reads_text_after_a_thinking_block(monkeypatch):
    calls = fake_sdk(monkeypatch, '{"tool": "search_docs", "args": {"query": "INC-301"}, "why": "find it"}')
    assert ClaudePolicy().next_step({"question": "q", "evidence": []}).tool == "search_docs"
    check_request(calls[0], "claude-sonnet-5-6")


def test_truncated_reply_raises_instead_of_ending_the_search(monkeypatch):
    fake_sdk(monkeypatch, "", stop="max_tokens")
    with pytest.raises(RuntimeError, match="max_tokens"):
        ClaudePolicy().next_step({"question": "q", "evidence": []})
