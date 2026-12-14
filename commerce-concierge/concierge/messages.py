"""Agent-to-agent messaging, modelled on the A2A protocol's ideas.

Each specialist agent publishes an AgentCard (name + the skills it accepts). The supervisor
sends signed envelopes. An agent refuses a message that is unsigned, signed with the wrong
key, or asks for a skill it does not offer. This is the control behind OWASP ASI07
(insecure inter-agent communication). Real A2A uses HTTPS, agent cards at a well-known URL
and OAuth; the checks are the same idea.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime


@dataclass
class AgentCard:
    name: str
    description: str
    skills: list[str]


@dataclass
class Envelope:
    sender: str
    recipient: str
    intent: str
    payload: dict
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    ts: str = field(default_factory=lambda: datetime.now(UTC).isoformat(timespec="seconds"))
    signature: str = ""

    def body(self) -> bytes:
        d = asdict(self)
        d.pop("signature")
        return json.dumps(d, sort_keys=True, default=str).encode()


class MessageRejected(Exception):
    pass


def sign(env: Envelope, key: bytes) -> Envelope:
    env.signature = hmac.new(key, env.body(), hashlib.sha256).hexdigest()
    return env


def verify(env: Envelope, key: bytes, card: AgentCard) -> None:
    expected = hmac.new(key, env.body(), hashlib.sha256).hexdigest()
    if not env.signature or not hmac.compare_digest(expected, env.signature):
        raise MessageRejected(f"{card.name}: bad or missing signature on message {env.id}")
    if env.recipient != card.name:
        raise MessageRejected(f"{card.name}: message addressed to {env.recipient}")
    if env.intent not in card.skills:
        raise MessageRejected(f"{card.name}: does not offer skill {env.intent!r}")
