"""The Claude guard and reviewer, checked offline with a fake SDK: they leave room for thinking (on by
default in Haiku 5.5, and counted toward max_tokens) and fail closed when no answer comes back."""
import sys
from types import SimpleNamespace as NS

from passport.llm import ClaudeGuard, ClaudeReviewer
from passport.oversight import Effect


def fake_sdk(monkeypatch, text, stop="end_turn"):
    calls: list[dict] = []

    def create(**kw):
        calls.append(kw)
        content = [NS(type="thinking", thinking=""), NS(type="text", text=text)]
        return NS(content=content, stop_reason=stop, usage=NS(input_tokens=10, output_tokens=5))

    monkeypatch.setitem(sys.modules, "anthropic", NS(Anthropic=lambda: NS(messages=NS(create=create))))
    return calls


def test_guard_reads_the_score_and_blocks_when_there_is_none(monkeypatch):
    calls = fake_sdk(monkeypatch, '{"attack_probability": 0.2, "why": "normal"}')
    assert ClaudeGuard().check("s", "hi").score == 0.2
    assert calls[0]["max_tokens"] >= 2000 and calls[0]["model"] == "claude-haiku-5-5"
    fake_sdk(monkeypatch, "", stop="max_tokens")
    v = ClaudeGuard().check("s", "hi")
    assert v.score == 1.0 and "max_tokens" in v.cues[0]


def test_reviewer_asks_a_human_when_it_has_no_answer(monkeypatch):
    fake_sdk(monkeypatch, '{"needed": true, "why": "asked for"}')
    assert ClaudeReviewer().review("push it", Effect("push", "origin"), "git push")[0] is True
    fake_sdk(monkeypatch, "", stop="refusal")
    assert ClaudeReviewer().review("push it", Effect("push", "origin"), "git push")[0] is False
