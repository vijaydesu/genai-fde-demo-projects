"""The Claude adapter, checked offline with a fake SDK: it leaves room for thinking (always on in
Claude 5.6, and counted toward max_tokens), reads text blocks by type and refuses a truncated reply."""
import sys
from types import SimpleNamespace as NS

import pytest

from memctl.llm import ClaudeAgent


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


def test_answer_comes_from_the_text_block(monkeypatch):
    calls = fake_sdk(monkeypatch, "Use host db-7.")
    task = NS(q="Which host?", needs=["host"])
    out = ClaudeAgent().run(task, [], {"host": "db-7"})
    assert out.answer == "Use host db-7." and out.success
    check_request(calls[0], "claude-sonnet-5-6")


def test_truncated_reply_raises(monkeypatch):
    fake_sdk(monkeypatch, "", stop="max_tokens")
    with pytest.raises(RuntimeError, match="max_tokens"):
        ClaudeAgent().run(NS(q="q", needs=[]), [], {})
