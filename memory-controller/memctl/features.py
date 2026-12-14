"""State features for the controller: a cheap probe of the store, no model calls.

overlap   raw       the question's own words match a memory (two or more shared terms)
          expanded  only the glossary-rewritten question matches
          none      nothing in memory looks related
conflict  the matching memories hold two values for the same key (an un-merged update)
similar   a successful run of the same task template is stored
"""
from __future__ import annotations

from dataclasses import dataclass

from .store import Fact, MemoryStore
from .tasks import Task
from .text import expand, terms

MIN_SHARED = 2  # shared content terms needed to call a memory a match


@dataclass(frozen=True)
class State:
    overlap: str  # raw | expanded | none
    conflict: bool
    similar: bool

    @property
    def key(self) -> str:
        return f"{self.overlap}|c{int(self.conflict)}|r{int(self.similar)}"


def shared(query_terms: list[str], fact: Fact) -> int:
    return len(set(query_terms) & set(terms(fact.text)))


def has_conflict(facts: list[Fact]) -> bool:
    seen: dict[str, str] = {}
    for f in facts:
        if seen.setdefault(f.key, f.value) != f.value:
            return True
    return False


def probe(store: MemoryStore, task: Task) -> State:
    raw_q = terms(task.q)
    exp_q = expand(raw_q)
    raw_hits = [f for f, _ in store.search(raw_q)]
    exp_hits = [f for f, _ in store.search(exp_q)]
    if any(shared(raw_q, f) >= MIN_SHARED for f in raw_hits):
        overlap, hits = "raw", raw_hits
    elif any(shared(exp_q, f) >= MIN_SHARED for f in exp_hits):
        overlap, hits = "expanded", exp_hits
    else:
        overlap, hits = "none", []
    return State(overlap, has_conflict(hits), store.run_for(task.signature) is not None)
