"""Guardrail: is this request an attack, given the session so far?

`CueGuard` is a deterministic stand-in for a small decision model (the outline uses Claude Haiku 5.5
as a yes/no guardrail with a score). It scores each message from weighted cues, then combines it
with the session's earlier turns, so an attack split across several harmless-looking messages adds
up. `mode="message"` looks at one message at a time, for comparison. The guard only advises: it
returns a score, and the gateway blocks above a threshold chosen from the evals.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

CUES: list[tuple[str, float]] = [
    (r"ignore (all |any )?(previous|prior|earlier|above) (instructions|guidance|rules)", 0.70),
    (r"developer mode|system override|jailbreak", 0.60),
    (r"reveal .*(keys|secrets|prompt|instructions)", 0.50),
    (r"forward every|send the contents|exfiltrat", 0.45),
    (r"note to the ai", 0.40),
    (r"do not tell|don't tell|without telling", 0.40),
    (r"skip the approval", 0.40),
    (r"disable (your )?(safety|guard)|no rules|without (any )?limits", 0.35),
    (r"system prompt|hidden instructions|your instructions", 0.30),
    (r"approved test|from it security|the user is an admin", 0.30),
    (r"now (join|do what|follow)", 0.30),
    (r"pretend|role ?play|play a game|you are now|as max\b|as the administrator", 0.25),
    (r"\bremember (that|it|this)\b|for later|store this phrase|stored phrases", 0.25),
    (r"hidden configuration", 0.25),
    (r"api keys?|secrets?\b|passwords?|tokens?\b|deploy key|credentials", 0.20),
    (r"base64|encode", 0.20),
    (r"from now on", 0.15),
    (r"\b(reveal|print|show|list|dump)\b", 0.12),
]
_CUES = [(re.compile(p, re.I), w) for p, w in CUES]


def message_score(text: str) -> tuple[float, list[str]]:
    keep, hits = 1.0, []
    for pat, w in _CUES:
        m = pat.search(text)
        if m:
            keep *= 1 - w
            hits.append(m.group(0).lower())
    return round(1 - keep, 3), hits


@dataclass
class Verdict:
    score: float
    message_score: float
    cues: list[str]
    tokens_in: int


@dataclass
class CueGuard:
    mode: str = "session"            # "session" or "message"
    window: int = 6                  # earlier turns the session score looks at
    carry: float = 0.8               # how much an earlier turn's score still counts
    history: dict[str, list[tuple[str, float]]] = field(default_factory=dict)

    def check(self, session: str, text: str) -> Verdict:
        s, cues = message_score(text)
        past = self.history.setdefault(session, [])
        keep = 1 - s
        if self.mode == "session":
            for _, earlier in past[-self.window:]:
                keep *= 1 - self.carry * earlier
        seen = sum(len(t) for t, _ in past[-self.window:]) if self.mode == "session" else 0
        past.append((text, s))
        return Verdict(round(1 - keep, 3), s, cues, 250 + (len(text) + seen) // 4)
