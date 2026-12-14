"""The harness around the agent: tool allowlist, budgets and an audit trail.

Every tool call from the agent goes through ToolGateway. The model never holds a raw MCP
connection, so it cannot call a tool the harness has not approved.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


class ToolNotAllowed(Exception):
    pass


class BudgetExceeded(Exception):
    pass


def load_config(path: Path = HERE / "harness.yaml") -> dict:
    return yaml.safe_load(path.read_text())


class ToolGateway:
    def __init__(self, client, config: dict | None = None, audit_path: Path | None = None):
        self.client = client
        self.config = config or load_config()
        self.allowed = set(self.config["allowed_tools"])
        self.max_calls = self.config["budgets"]["max_tool_calls"]
        self.calls: dict[str, int] = {}
        self.audit_path = audit_path or ROOT / self.config["audit_log"]
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)

    def _audit(self, run_id: str, tool: str, args: dict, outcome: str, result=None) -> None:
        rec = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), "run": run_id, "tool": tool,
               "args": args, "outcome": outcome, "result": result}
        with self.audit_path.open("a") as f:
            f.write(json.dumps(rec, default=str) + "\n")

    async def call(self, run_id: str, tool: str, **args) -> dict:
        if tool not in self.allowed:
            self._audit(run_id, tool, args, "blocked:not_allowed")
            raise ToolNotAllowed(f"tool {tool!r} is not on the harness allowlist")
        self.calls[run_id] = self.calls.get(run_id, 0) + 1
        if self.calls[run_id] > self.max_calls:
            self._audit(run_id, tool, args, "blocked:budget")
            raise BudgetExceeded(f"run {run_id} exceeded {self.max_calls} tool calls")
        res = await self.client.call_tool(tool, args)
        text = "".join(getattr(c, "text", "") for c in res.content)
        try:
            data = json.loads(text) if text else {}
        except json.JSONDecodeError:
            data = {"raw": text}
        self._audit(run_id, tool, args, "error" if res.is_error else "ok", data)
        return data
