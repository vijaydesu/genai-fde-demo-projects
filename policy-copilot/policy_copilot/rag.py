"""The RAG pipeline: retrieve -> gate -> build context -> generate -> verify citations."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .ingest import Chunk, load_corpus
from .llm import ABSTAIN, LLM, get_llm
from .retrieval import HybridRetriever

SYSTEM_PROMPT = """You are Policy Copilot, an assistant that answers employee questions about company policy.

Rules:
- Answer ONLY from the documents provided. Each document has an id.
- After every sentence, cite the document id in square brackets, e.g. [travel-expense#hotels].
- Quote numbers, limits and deadlines exactly as written.
- If the documents do not contain the answer, reply exactly: "I don't know based on the policies I can access."
- Keep answers to 1-3 sentences. Do not add advice that is not in the documents."""

CITE_RE = re.compile(r"\[([a-z0-9\-]+#[a-z0-9\-]+)\]")
MIN_COVERAGE = 0.5  # retrieval gate: unless MORE than half the query terms are covered, abstain without calling the model


@dataclass
class Answer:
    text: str
    citations: list[str]
    contexts: list[Chunk] = field(default_factory=list)
    abstained: bool = False
    model: str = ""

    def to_dict(self) -> dict:
        return {
            "answer": self.text,
            "citations": self.citations,
            "abstained": self.abstained,
            "model": self.model,
            "sources": [{"id": c.id, "title": c.title, "section": c.section} for c in self.contexts],
        }


def build_prompt(question: str, chunks: list[Chunk]) -> str:
    docs = "\n".join(f'<document id="{c.id}">\n{c.text}\n</document>' for c in chunks)
    return f"<documents>\n{docs}\n</documents>\n\n<question>\n{question}\n</question>"


class PolicyCopilot:
    def __init__(self, llm: LLM | None = None, k: int = 4):
        self.llm = llm or get_llm()
        self.retriever = HybridRetriever(load_corpus())
        self.k = k

    def ask(self, question: str, role: str = "employee") -> Answer:
        hits = self.retriever.search(question, role=role, k=self.k)
        if not hits or hits[0].score <= MIN_COVERAGE:
            return Answer(ABSTAIN, [], [h.chunk for h in hits], abstained=True, model="retrieval-gate")
        contexts = [h.chunk for h in hits]
        raw = self.llm.complete(SYSTEM_PROMPT, build_prompt(question, contexts))
        allowed_ids = {c.id for c in contexts}
        cited = [c for c in dict.fromkeys(CITE_RE.findall(raw))]
        # Never trust citations blindly: drop any id that was not in the provided context.
        valid = [c for c in cited if c in allowed_ids]
        abstained = raw.strip().startswith("I don't know") or not valid
        text = ABSTAIN if abstained else raw
        return Answer(text, [] if abstained else valid, contexts, abstained, self.llm.name)
