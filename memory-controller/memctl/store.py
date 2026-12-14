"""The memory store: SQLite tables for facts and successful runs, BM25 search, merge and forget.

The controller never changes this store's code; it only chooses which operation to call.
Facts carry a key and a version so that an update ("the VPN gateway moved") leaves two
conflicting memories until something merges them.
"""
from __future__ import annotations

import json
import logging
import math
import sqlite3
from dataclasses import dataclass, field

import bm25s

from .text import terms

logging.getLogger("bm25s").setLevel(logging.WARNING)


@dataclass(frozen=True)
class Fact:
    id: int
    key: str
    value: str
    version: int
    text: str

    @property
    def tokens(self) -> int:
        return token_count(self.text)


@dataclass(frozen=True)
class Run:
    signature: str
    text: str
    facts: dict[str, str] = field(default_factory=dict)  # key -> value the run relied on

    @property
    def tokens(self) -> int:
        return token_count(self.text)


def token_count(text: str) -> int:
    """Rough tokenizer stand-in: about 1.3 tokens per word."""
    return math.ceil(1.3 * len(text.split()))


class MemoryStore:
    def __init__(self, path: str = ":memory:"):
        self.db = sqlite3.connect(path)
        self.db.executescript(
            """CREATE TABLE IF NOT EXISTS facts(id INTEGER PRIMARY KEY, key TEXT, value TEXT, version INTEGER, text TEXT);
               CREATE TABLE IF NOT EXISTS runs(signature TEXT PRIMARY KEY, text TEXT, facts TEXT);"""
        )

    # ---- writes -------------------------------------------------------------------------
    def store(self, key: str, value: str, text: str) -> Fact:
        version = 1 + (self.db.execute("SELECT COALESCE(MAX(version), 0) FROM facts WHERE key=?", (key,)).fetchone()[0])
        cur = self.db.execute("INSERT INTO facts(key, value, version, text) VALUES (?,?,?,?)", (key, value, version, text))
        return Fact(cur.lastrowid, key, value, version, text)

    def store_run(self, signature: str, text: str, facts: dict[str, str]) -> None:
        self.db.execute("INSERT OR REPLACE INTO runs VALUES (?,?,?)", (signature, text, json.dumps(facts)))

    def merge(self) -> int:
        """Keep only the newest version of each key. Returns how many stale facts were dropped."""
        cur = self.db.execute("DELETE FROM facts WHERE version < (SELECT MAX(version) FROM facts f WHERE f.key = facts.key)")
        return cur.rowcount

    def forget(self, fact_id: int) -> None:
        self.db.execute("DELETE FROM facts WHERE id=?", (fact_id,))

    # ---- reads --------------------------------------------------------------------------
    def facts(self) -> list[Fact]:
        return [Fact(*r) for r in self.db.execute("SELECT id, key, value, version, text FROM facts ORDER BY id")]

    def run_for(self, signature: str | None) -> Run | None:
        if not signature:
            return None
        row = self.db.execute("SELECT signature, text, facts FROM runs WHERE signature=?", (signature,)).fetchone()
        return Run(row[0], row[1], json.loads(row[2])) if row else None

    def search(self, query_terms: list[str], k: int = 3) -> list[tuple[Fact, float]]:
        """BM25 over fact texts. Returns at most k facts with a positive score, best first."""
        facts = self.facts()
        if not facts or not query_terms:
            return []
        index = bm25s.BM25()
        index.index([terms(f.text) or ["_"] for f in facts], show_progress=False)
        scores = index.get_scores(query_terms)
        ranked = sorted(((f, float(s)) for f, s in zip(facts, scores, strict=True) if s > 0), key=lambda x: (-x[1], -x[0].id))
        return ranked[:k]

    def __len__(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
