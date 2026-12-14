"""HTTP API. Run: uvicorn policy_copilot.api:app --reload

The caller's role comes from the X-User-Role header to keep the demo simple.
In production, read it from the verified SSO token (OIDC groups claim), never from the client.
"""
from __future__ import annotations

from fastapi import FastAPI, Header
from pydantic import BaseModel, Field

from .rag import PolicyCopilot

app = FastAPI(title="Policy Copilot", version="1.0")
copilot = PolicyCopilot()
ROLES = {"employee", "manager", "finance", "hr"}


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "model": copilot.llm.name, "chunks": len(copilot.retriever.chunks)}


@app.post("/ask")
def ask(req: AskRequest, x_user_role: str = Header(default="employee")) -> dict:
    role = x_user_role if x_user_role in ROLES else "employee"
    return copilot.ask(req.question, role=role).to_dict() | {"role": role}
