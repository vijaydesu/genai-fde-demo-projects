"""Tokenizer shared by the retrievers, the reader and the navigator."""
from __future__ import annotations

import re

STOPWORDS = set(
    """a an and are as at be by did do does for from had has have how in into is it its of on or our
    the their this to was were what when which who with year end during company much many""".split()
)
_WORD = re.compile(r"[a-z0-9]+")
YEAR = re.compile(r"\bFY(20\d\d)\b", re.I)


def normalize(t: str) -> str:
    if t.endswith("ies") and len(t) > 4:
        return t[:-3] + "y"
    if t.endswith("s") and not t.endswith("ss") and len(t) > 3:
        return t[:-1]
    return t


def tokenize(text: str) -> list[str]:
    return [normalize(t) for t in _WORD.findall(text.lower())]


def terms(text: str) -> list[str]:
    """Content terms: no stopwords, no fiscal-year tokens."""
    return [t for t in tokenize(YEAR.sub(" ", text)) if t not in STOPWORDS and len(t) > 1]
