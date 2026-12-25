"""Model provider layer.

Every model call in the project goes through `get_llm()`. It picks a provider from
environment variables so the same code runs:

* with Claude      -> set ANTHROPIC_API_KEY (optional LLM_MODEL, default claude-sonnet-5-6)
* with OpenAI      -> set OPENAI_API_KEY   (optional LLM_MODEL, default gpt-5.6)
* fully offline    -> set nothing; a deterministic MockLLM is used so tests and evals run
                      anywhere, including CI, with no key and no cost.

The MockLLM is NOT a language model. It is an extractive stand-in that follows the same
input/output contract (documents in <document> tags, answer with [citation] markers), so
the retrieval, citation, abstention and evaluation code paths are exercised for real.
"""
from __future__ import annotations

import os
import re
from typing import Protocol

from .text import content_terms, expand_terms

ABSTAIN = "I don't know based on the policies I can access."


class LLM(Protocol):
    name: str

    def complete(self, system: str, prompt: str) -> str: ...


class AnthropicLLM:
    def __init__(self, model: str | None = None):
        import anthropic  # imported lazily so offline runs need no SDK

        self.client = anthropic.Anthropic()
        self.model = model or os.getenv("LLM_MODEL", "claude-sonnet-5-6")
        self.name = f"anthropic:{self.model}"

    def complete(self, system: str, prompt: str) -> str:
        # Thinking is always on for this model and counts toward max_tokens, so leave room for it.
        msg = self.client.messages.create(
            model=self.model,
            max_tokens=8000,
            output_config={"effort": "medium"},
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        if msg.stop_reason in ("max_tokens", "refusal"):      # no usable answer: fail loudly, don't parse half a reply
            raise RuntimeError(f"Claude stopped early: {msg.stop_reason}")
        return "".join(block.text for block in msg.content if getattr(block, "type", "") == "text").strip()


class OpenAILLM:
    def __init__(self, model: str | None = None):
        from openai import OpenAI

        self.client = OpenAI()
        self.model = model or os.getenv("LLM_MODEL", "gpt-5.6")
        self.name = f"openai:{self.model}"

    def complete(self, system: str, prompt: str) -> str:
        resp = self.client.chat.completions.create(
            model=self.model,
            temperature=0,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        )
        return (resp.choices[0].message.content or "").strip()


DOC_RE = re.compile(r'<document id="([^"]+)">\s*(.*?)\s*</document>', re.S)
Q_RE = re.compile(r"<question>\s*(.*?)\s*</question>", re.S)


class MockLLM:
    """Deterministic extractive answerer used when no API key is set."""

    name = "mock:extractive"

    def complete(self, system: str, prompt: str) -> str:
        docs = DOC_RE.findall(prompt)
        qm = Q_RE.search(prompt)
        if not docs or not qm:
            return ABSTAIN
        expanded = expand_terms(content_terms(qm.group(1)))
        if not expanded:
            return ABSTAIN
        scored = []
        for doc_id, text in docs:
            for sent in re.split(r"(?<=[.!?])\s+", text):
                s_terms = set(content_terms(sent))
                overlap = sum(1 for variants in expanded.values() if variants & s_terms)
                if overlap:
                    scored.append((overlap / len(expanded), overlap, sent.strip(), doc_id))
        if not scored:
            return ABSTAIN
        scored.sort(key=lambda x: (-x[0], -x[1]))
        best = scored[0][0]
        if best < 0.34:
            return ABSTAIN
        picked, seen = [], set()
        for cov, _, sent, doc_id in scored:
            if cov >= best * 0.75 and sent not in seen and len(picked) < 2:
                picked.append(f"{sent} [{doc_id}]")
                seen.add(sent)
        return " ".join(picked)


def get_llm() -> LLM:
    if os.getenv("ANTHROPIC_API_KEY"):
        return AnthropicLLM()
    if os.getenv("OPENAI_API_KEY"):
        return OpenAILLM()
    return MockLLM()
