"""Three classic retrievers. Each returns line spans (best first) for the shared reader.

* BM25Pages   : keyword search over whole pages (bm25s). The "plain BM25" baseline.
* ChunkEmbed  : fixed 10-line chunks, dense vectors, cosine top-k. The usual vector-DB setup.
* HybridRerank: the same chunks, BM25 + vectors fused with reciprocal rank fusion, then reranked.

The dense model is TF-IDF over words and word pairs so the project runs offline. Swap
`TfidfEmbedder` for a real embedding model by keeping the `fit` / `embed` interface.
"""
from __future__ import annotations

import logging
import math
from collections import Counter

import bm25s
import numpy as np

from .doc import Document
from .reader import Span
from .text import terms, tokenize

CHUNK_LINES = 10
logging.getLogger("bm25s").setLevel(logging.WARNING)


def _bm25(texts: list[str]) -> bm25s.BM25:
    index = bm25s.BM25()
    index.index([tokenize(t) for t in texts], show_progress=False)
    return index


def _bm25_scores(index: bm25s.BM25, query: str, n: int) -> np.ndarray:
    q = [t for t in tokenize(query) if t in index.vocab_dict] or ["__none__"]
    return np.asarray(index.get_scores(q)) if q != ["__none__"] else np.zeros(n)


class TfidfEmbedder:
    def fit(self, texts: list[str]) -> TfidfEmbedder:
        feats = [self._features(t) for t in texts]
        df = Counter(f for fs in feats for f in set(fs))
        self.vocab = {f: i for i, f in enumerate(sorted(df))}
        n = len(texts)
        self.idf = np.array([math.log((1 + n) / (1 + df[f])) + 1 for f in sorted(df)])
        return self

    @staticmethod
    def _features(text: str) -> list[str]:
        t = terms(text)
        return t + [f"{a}_{b}" for a, b in zip(t, t[1:], strict=False)]

    def embed(self, texts: list[str]) -> np.ndarray:
        mat = np.zeros((len(texts), len(self.vocab)))
        for r, t in enumerate(texts):
            for f, c in Counter(self._features(t)).items():
                if f in self.vocab:
                    mat[r, self.vocab[f]] = c
        mat *= self.idf
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        return mat / np.where(norms == 0, 1, norms)


class BM25Pages:
    name = "bm25-pages"

    def __init__(self, doc: Document, k: int = 2):
        self.doc, self.k = doc, k
        self.pages = doc.pages()
        self.index = _bm25(["\n".join(doc.lines[a - 1:b]) for _, a, b in self.pages])

    def retrieve(self, question: str) -> list[Span]:
        s = _bm25_scores(self.index, question, len(self.pages))
        return [(self.pages[i][1], self.pages[i][2]) for i in np.argsort(-s, kind="stable")[: self.k]]


def chunks(doc: Document, size: int = CHUNK_LINES) -> list[Span]:
    return [(a, min(a + size - 1, len(doc))) for a in range(1, len(doc) + 1, size)]


class ChunkEmbed:
    name = "chunk-embed"

    def __init__(self, doc: Document, k: int = 4):
        self.doc, self.k = doc, k
        self.spans = chunks(doc)
        texts = ["\n".join(doc.lines[a - 1:b]) for a, b in self.spans]
        self.embedder = TfidfEmbedder().fit(texts)
        self.vectors = self.embedder.embed(texts)

    def retrieve(self, question: str) -> list[Span]:
        sims = self.vectors @ self.embedder.embed([question])[0]
        return [self.spans[i] for i in np.argsort(-sims, kind="stable")[: self.k]]


class HybridRerank(ChunkEmbed):
    name = "hybrid-rerank"

    def __init__(self, doc: Document, k: int = 4, rrf_k: int = 60):
        super().__init__(doc, k)
        self.rrf_k = rrf_k
        self.texts = ["\n".join(doc.lines[a - 1:b]) for a, b in self.spans]
        self.index = _bm25(self.texts)

    def retrieve(self, question: str) -> list[Span]:
        bm = _bm25_scores(self.index, question, len(self.spans))
        dense = self.vectors @ self.embedder.embed([question])[0]
        fused: dict[int, float] = {}
        for ranking in (np.argsort(-bm, kind="stable"), np.argsort(-dense, kind="stable")):
            for rank, i in enumerate(ranking):
                fused[int(i)] = fused.get(int(i), 0.0) + 1.0 / (self.rrf_k + rank + 1)
        cands = sorted(fused, key=lambda i: -fused[i])[: self.k * 3]
        q = set(terms(question))
        # rerank: share of question terms covered (a cross-encoder or rerank API goes here)
        cands.sort(key=lambda i: (-len(q & set(terms(self.texts[i]))), -fused[i]))
        return [self.spans[i] for i in cands[: self.k]]
