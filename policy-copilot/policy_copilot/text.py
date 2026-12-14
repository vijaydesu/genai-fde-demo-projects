"""Tiny text utilities shared by retrieval, the mock model and the evals."""
from __future__ import annotations

import re

STOPWORDS = set(
    """a an and are as at be been but by can could do does for from had has have how i if in into is it
    its me my of on or our per please should so that the their them then there these this those to up
    us was we what when where which who why will with would you your any all company policy policies
    much many long get one also must may only than more over other""".split()
)

_WORD = re.compile(r"[a-z0-9]+")


def normalize(token: str) -> str:
    """Very light stemming: enough to match 'receipts' with 'receipt', 'days' with 'day'."""
    for suffix in ("ing", "ed"):
        if token.endswith(suffix) and len(token) > len(suffix) + 3:
            return token[: -len(suffix)]
    if token.endswith("ies") and len(token) > 4:
        return token[:-3] + "y"
    if token.endswith("s") and not token.endswith("ss") and len(token) > 3:
        return token[:-1]
    return token


def tokenize(text: str) -> list[str]:
    return [normalize(t) for t in _WORD.findall(text.lower())]


def content_terms(text: str) -> list[str]:
    return [t for t in tokenize(text) if t not in STOPWORDS and len(t) > 1]


# Query rewriting: a small domain glossary maps how people ask to how policies are written.
# Real systems learn these from search logs or let an LLM rewrite the query.
SYNONYMS: dict[str, set[str]] = {
    "minimum": {"least"}, "length": {"long", "character"}, "approve": {"approval"},
    "remotely": {"remote"}, "keep": {"kept"}, "vacation": {"pto"}, "holiday": {"pto"},
    "laptop": {"device"}, "salary": {"compensation"},
}


def expand_terms(terms: list[str]) -> dict[str, set[str]]:
    """Return each query term with its accepted variants (the term itself included)."""
    return {t: {t} | SYNONYMS.get(t, set()) for t in terms}
