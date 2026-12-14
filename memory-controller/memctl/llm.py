"""Optional: let Claude do the tasks, with the controller still choosing what memory it sees.

    export ANTHROPIC_API_KEY=...            # uv sync --extra llm
    uv run python -m memctl.run --agent claude --passes 3

Success is checked the same way as the mock: the answer must name the current value of every
fact the task needs. Input tokens come from the API's usage report. Not exercised by the offline
tests (no key in CI).
"""
from __future__ import annotations

import os

from .agent import Outcome, context_tokens
from .store import Fact, Run
from .tasks import Task

SYSTEM = """You are the platform team's helpdesk agent. Use the memories provided, if any.
If two memories disagree about the same thing, say you cannot tell which is current.
Answer in at most two sentences and name the specific host, job, command, window or value you used.
If you need a fact that is not in the memories, say: I don't know."""


class ClaudeAgent:
    name = "claude"

    def __init__(self, model: str | None = None):
        import anthropic

        self.client = anthropic.Anthropic()
        self.model = model or os.getenv("LLM_MODEL", "claude-sonnet-5-5")

    def run(self, task: Task, context: list[Fact | Run], truth: dict[str, str]) -> Outcome:
        mem = "\n".join(f"<memory>{c.text}</memory>" for c in context) or "<memory>none</memory>"
        resp = self.client.messages.create(model=self.model, max_tokens=300, system=SYSTEM,
                                           messages=[{"role": "user", "content": f"{mem}\n\nTask: {task.q}"}])
        answer = "".join(b.text for b in resp.content if b.type == "text").strip()
        ok = all(truth.get(k, "\0").lower() in answer.lower() for k in task.needs)
        return Outcome(ok, 1, resp.usage.input_tokens, context_tokens(context), answer)
