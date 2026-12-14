"""Hybrid, permission-aware retrieval.

Pipeline:  ACL filter -> BM25 (keywords)  \
                       -> dense vectors    -> reciprocal-rank fusion -> rerank -> top-k

The dense embedder here is TF-IDF over words and word pairs so the demo runs offline.
Swap `TfidfEmbedder` for a neural embedding model (Voyage, OpenAI, Cohere, a local
sentence-transformer) by implementing the same `fit`/`embed` interface.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

import numpy as np

from .ingest import Chunk
from .text import content_terms, expand_terms


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.docs, self.k1, self.b = docs, k1, b
        self.avgdl = sum(map(len, docs)) / max(len(docs), 1)
        df = Counter(t for d in docs for t in set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.tf = [Counter(d) for d in docs]

    def scores(self, query: list[str]) -> np.ndarray:
        out = np.zeros(len(self.docs))
        for i, (tf, d) in enumerate(zip(self.tf, self.docs, strict=False)):
            for t in query:
                if t in tf:
                    f = tf[t]
                    out[i] += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * len(d) / self.avgdl))
        return out


class TfidfEmbedder:
    """Stand-in for an embedding model: unigram + bigram TF-IDF, L2-normalised."""

    def fit(self, texts: list[str]) -> TfidfEmbedder:
        feats = [self._features(t) for t in texts]
        df = Counter(f for fs in feats for f in set(fs))
        self.vocab = {f: i for i, f in enumerate(sorted(df))}
        n = len(texts)
        self.idf = np.array([math.log((1 + n) / (1 + df[f])) + 1 for f in sorted(df)])
        return self

    @staticmethod
    def _features(text: str) -> list[str]:
        terms = content_terms(text)
        return terms + [f"{a}_{b}" for a, b in zip(terms, terms[1:], strict=False)]

    def embed(self, texts: list[str]) -> np.ndarray:
        mat = np.zeros((len(texts), len(self.vocab)))
        for r, t in enumerate(texts):
            for f, c in Counter(self._features(t)).items():
                if f in self.vocab:
                    mat[r, self.vocab[f]] = c
        mat *= self.idf
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        return mat / np.where(norms == 0, 1, norms)


def overlap_rerank(query_terms: dict[str, set[str]], chunk: Chunk) -> float:
    """Cheap reranker: share of query terms (or their synonyms) covered by the chunk.
    In production use a cross-encoder or a rerank API here."""
    if not query_terms:
        return 0.0
    chunk_terms = set(content_terms(chunk.text))
    return sum(1 for variants in query_terms.values() if variants & chunk_terms) / len(query_terms)


@dataclass
class Hit:
    chunk: Chunk
    score: float  # rerank score: share of query terms covered (0-1)


class HybridRetriever:
    def __init__(self, chunks: list[Chunk], rrf_k: int = 60):
        self.chunks = chunks
        self.rrf_k = rrf_k
        self.bm25 = BM25([content_terms(c.text) for c in chunks])
        self.embedder = TfidfEmbedder().fit([c.text for c in chunks])
        self.vectors = self.embedder.embed([c.text for c in chunks])

    def search(self, query: str, role: str, k: int = 4) -> list[Hit]:
        allowed = [i for i, c in enumerate(self.chunks) if c.visible_to(role)]  # ACL first, always
        if not allowed:
            return []
        expanded = expand_terms(content_terms(query))           # query rewriting step
        q_terms = sorted({v for vs in expanded.values() for v in vs})
        bm = self.bm25.scores(q_terms)[allowed]
        dense = (self.vectors[allowed] @ self.embedder.embed([query + " " + " ".join(q_terms)])[0])
        fused: dict[int, float] = {}
        for ranking in (np.argsort(-bm), np.argsort(-dense)):
            for rank, local in enumerate(ranking):
                idx = allowed[local]
                fused[idx] = fused.get(idx, 0.0) + 1.0 / (self.rrf_k + rank + 1)
        candidates = sorted(fused, key=fused.get, reverse=True)[: k * 3]
        hits = [Hit(self.chunks[i], overlap_rerank(expanded, self.chunks[i])) for i in candidates]
        hits.sort(key=lambda h: (-h.score, -fused[self.chunks.index(h.chunk)]))
        return hits[:k]
