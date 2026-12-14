"""Mask secrets and personal data before anything reaches a model, a tool or the log.

Patterns are deliberately simple; production systems add a trained PII detector on top.
"""
from __future__ import annotations

import re

PATTERNS: dict[str, re.Pattern] = {
    "aws_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "api_key": re.compile(r"\b(?:sk|pk)-[A-Za-z0-9-]{16,}\b"),
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "card": re.compile(r"\b(?:\d[ -]?){13,16}\b"),
    "us_ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "phone": re.compile(r"\+?\d{1,3}[ .-]?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}\b"),
}


def redact(text: str) -> tuple[str, list[str]]:
    found: list[str] = []
    for name, pat in PATTERNS.items():
        if pat.search(text):
            found.append(name)
            text = pat.sub(f"[{name.upper()}]", text)
    return text, found


def redact_args(args: dict) -> tuple[dict, list[str]]:
    out, found = {}, []
    for k, v in args.items():
        if isinstance(v, str):
            v, f = redact(v)
            found += f
        out[k] = v
    return out, found
