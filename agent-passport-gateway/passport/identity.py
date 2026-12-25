"""Short-lived, signed agent identities (JWT, HS256).

Each agent *run* gets its own token: which agent, which run, which tools, and when it expires.
The gateway rejects a call with no token, a bad signature, an expired token, or a tool the token
doesn't grant. Keep the signing key in an environment variable, never in the repository.
"""
from __future__ import annotations

import os
import secrets
import time
import uuid
from dataclasses import dataclass

import jwt

from .config import load_agents

ISSUER = "agent-passport-gateway"


class IdentityError(Exception):
    pass


@dataclass(frozen=True)
class Passport:
    agent: str
    run: str
    tools: tuple[str, ...]
    expires: int
    purpose: str = ""          # what the user asked for, signed so injected text can't rewrite it


class Issuer:
    def __init__(self, key: str | None = None, agents: dict | None = None):
        self.key = key or os.getenv("PASSPORT_SIGNING_KEY") or secrets.token_hex(32)   # random per process if unset
        self.agents = agents or load_agents()

    def mint(self, agent: str, ttl_s: int = 900, tools: list[str] | None = None, now: float | None = None,
             purpose: str = "") -> str:
        if agent not in self.agents:
            raise IdentityError(f"unknown agent {agent!r}")
        allowed = self.agents[agent]["tools"]
        tools = tools or allowed
        if not set(tools) <= set(allowed):
            raise IdentityError(f"{agent} may not be granted {sorted(set(tools) - set(allowed))}")
        now = int(now if now is not None else time.time())
        claims = {"iss": ISSUER, "sub": agent, "run": uuid.uuid4().hex[:12], "tools": tools, "iat": now, "exp": now + ttl_s,
                  "purpose": purpose}
        return jwt.encode(claims, self.key, algorithm="HS256")

    def verify(self, token: str | None, tool: str) -> Passport:
        if not token:
            raise IdentityError("no agent token")
        try:
            c = jwt.decode(token, self.key, algorithms=["HS256"], issuer=ISSUER, options={"require": ["exp", "sub", "run"]})
        except jwt.ExpiredSignatureError as e:
            raise IdentityError("token expired") from e
        except jwt.InvalidTokenError as e:
            raise IdentityError(f"invalid token: {e.__class__.__name__}") from e
        if tool not in c["tools"]:
            raise IdentityError(f"token does not grant {tool}")
        return Passport(c["sub"], c["run"], tuple(c["tools"]), c["exp"], c.get("purpose", ""))
