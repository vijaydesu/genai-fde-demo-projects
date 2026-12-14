"""Tokenizing, light stemming and glossary-based query rewriting (shared by the store, the probe and the tests)."""
from __future__ import annotations

import re
from functools import cache
from pathlib import Path

import yaml

DATA = Path(__file__).resolve().parent.parent / "data"

STOPWORDS = set(
    """a an and are as at be by can could do does for from had has have how i if in into is it its
    of on or our over should so that the their then there these this to up us was we what when where
    which who why will with would you your use used now then after before on outside""".split()
)
_WORD = re.compile(r"[a-z0-9]+")


def normalize(word: str) -> str:
    """Very light stemming so 'restored', 'restore' and 'restores' meet: strip one common suffix."""
    for suffix in ("ing", "ed", "es", "s", "e"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def terms(text: str) -> list[str]:
    """Content terms: lower-cased, stop words dropped, lightly stemmed."""
    return [normalize(w) for w in _WORD.findall(text.lower()) if w not in STOPWORDS]


@cache
def glossary() -> dict[str, tuple[str, ...]]:
    raw = yaml.safe_load((DATA / "glossary.yaml").read_text(encoding="utf-8"))
    return {normalize(k): tuple(normalize(v) for v in vs) for k, vs in raw.items()}


def expand(query_terms: list[str]) -> list[str]:
    """The re-query step: keep every term and add the glossary's rewrites."""
    out = list(query_terms)
    for t in query_terms:
        out.extend(glossary().get(t, ()))
    return list(dict.fromkeys(out))
