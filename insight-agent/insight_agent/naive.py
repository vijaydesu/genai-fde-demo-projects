"""Baseline: classic one-shot RAG. Retrieve once with the raw question, answer from the top document.

Kept in the repo on purpose: the evals run both systems so you can see which questions need an agent.
"""
from __future__ import annotations

import re

from .knowledge import DocIndex


class NaiveRAG:
    name = "naive-rag"

    def __init__(self):
        self.index = DocIndex()

    def ask(self, question: str) -> dict:
        hits = self.index.search(question, k=3)
        if not hits or hits[0]["coverage"] < 0.3:
            return {"answer": "I don't know.", "citations": [], "tool_calls": 1}
        doc = self.index.read(hits[0]["doc_id"])["text"]
        q = set(re.findall(r"[a-z0-9\-]{4,}", question.lower()))
        sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+|\n", doc) if x.strip() and not x.startswith("#")]
        best = max(sents, key=lambda x: len(q & set(re.findall(r"[a-z0-9\-]{4,}", x.lower()))))
        return {"answer": f"{best} [doc:{hits[0]['doc_id']}]", "citations": [f"doc:{hits[0]['doc_id']}"], "tool_calls": 2}
