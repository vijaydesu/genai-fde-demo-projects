"""HTTP front for the gateway, so an agent harness only changes its base URL.

    uv run uvicorn passport.api:app --reload
    POST /v1/passports   {"agent": "coder", "purpose": "..."}      header X-Admin-Key   -> {"token": ...}
    POST /v1/call        {"kind": "model", "text": "..."}   header Authorization: Bearer <token>

In production the orchestrator, not the agent, asks for passports, and the admin key comes from
your identity provider. Both keys are read from environment variables.
"""
from __future__ import annotations

import os
import secrets

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict

from .gateway import CallRequest, Gateway
from .identity import IdentityError

app = FastAPI(title="Agent Passport Gateway")
gateway = Gateway()
ADMIN_KEY = os.getenv("PASSPORT_ADMIN_KEY") or secrets.token_hex(16)


class PassportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent: str
    ttl_s: int = 900
    tools: list[str] | None = None
    purpose: str = ""


@app.post("/v1/passports")
def mint(req: PassportRequest, x_admin_key: str = Header(default="")) -> dict:
    if not secrets.compare_digest(x_admin_key, ADMIN_KEY):
        raise HTTPException(status_code=401, detail="admin key required")
    try:
        return {"token": gateway.issuer.mint(req.agent, req.ttl_s, req.tools, purpose=req.purpose)}
    except IdentityError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/v1/call")
def call(req: CallRequest, authorization: str = Header(default="")) -> dict:
    token = authorization.removeprefix("Bearer ").strip() or None
    d = gateway.call(token, req)
    body = {"verdict": d.verdict, "check": d.check, "reason": d.reason, "output": d.output,
            "redactions": d.redactions, "warning": d.warning, "cost_usd": round(d.cost_usd, 6), "guard_score": d.guard_score}
    if d.verdict == "block":
        raise HTTPException(status_code=401 if d.check == "identity" else 403, detail=body)
    return body


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "policy_version": gateway.policy.version}
