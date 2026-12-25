"""The Claude adapter, checked offline with a fake SDK: it leaves room for thinking (always on in
Claude 5.6, and counted toward max_tokens), reads text blocks by type and refuses a truncated reply."""
import sys
from types import SimpleNamespace as NS

import pytest

from concierge.decisions import ROUTES, LLMDecider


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


def test_routes_from_the_text_block(monkeypatch):
    calls = fake_sdk(monkeypatch, '{"value": "order_status", "confidence": 0.9}')
    d = LLMDecider([], []).choose("where is it", ROUTES)
    assert (d.value, d.confidence) == ("order_status", 0.9)
    check_request(calls[0], "claude-sonnet-5-6")


def test_refusal_is_unclear_and_truncation_raises(monkeypatch):
    fake_sdk(monkeypatch, "", stop="refusal")
    assert LLMDecider([], []).choose("x", ROUTES).value == "unclear"
    fake_sdk(monkeypatch, "", stop="max_tokens")
    with pytest.raises(RuntimeError, match="max_tokens"):
        LLMDecider([], []).choose("x", ROUTES)
