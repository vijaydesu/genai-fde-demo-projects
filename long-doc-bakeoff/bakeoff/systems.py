"""The four contestants behind one interface: ask(question) -> Result."""
from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from pathlib import Path

from mcp.client.client import Client
from mcp.client.stdio import StdioServerParameters

from . import doc_server
from .doc import Document, load
from .navigator import Gateway, navigate
from .reader import Answer, Context, read
from .retrievers import BM25Pages, ChunkEmbed, HybridRerank


@dataclass
class Result:
    system: str
    answer: Answer
    context_tokens: int
    tool_calls: int
    ms: float
    trace: list[str]


class RetrieverSystem:
    def __init__(self, retriever):
        self.retriever, self.name = retriever, retriever.name

    async def ask(self, question: str) -> Result:
        t = time.perf_counter()
        ctx = Context(self.retriever.doc, self.retriever.retrieve(question))
        ans = read(question, ctx)
        return Result(self.name, ans, ctx.n_tokens(), 0, (time.perf_counter() - t) * 1000,
                      [f"retrieved {ctx.spans}", f"answer: {ans.text}"])


class NavigatorSystem:
    name = "agentic-navigator"

    def __init__(self, client: Client, doc: Document):
        self.client, self.doc = client, doc

    async def ask(self, question: str) -> Result:
        t = time.perf_counter()
        gw = Gateway(self.client)
        run = await navigate(gw, question)
        return Result(self.name, run.answer, Context(self.doc, run.spans).n_tokens(), run.tool_calls,
                      (time.perf_counter() - t) * 1000, run.trace)


def baselines(doc: Document | None = None) -> list[RetrieverSystem]:
    doc = doc or load()
    return [RetrieverSystem(BM25Pages(doc)), RetrieverSystem(ChunkEmbed(doc)), RetrieverSystem(HybridRerank(doc))]


def connect(stdio: bool = False) -> Client:
    """MCP client for the document server: in-process by default, or a real stdio subprocess."""
    if stdio:
        script = Path(__file__).resolve().parent / "doc_server.py"
        return Client(StdioServerParameters(command=sys.executable, args=[str(script)]))
    return Client(doc_server.mcp)
