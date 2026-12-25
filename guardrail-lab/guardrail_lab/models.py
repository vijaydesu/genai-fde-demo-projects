"""Model layer.

`NaiveModel` is a deliberately gullible stand-in for an LLM. It follows instructions it finds
anywhere in its input, leaks its system prompt when asked, and does whatever refund it is told.
That is the point of the lab: OWASP's 2026 guidance assumes the model WILL be fooled, so the
defenses must live in code around the model. Run the red team with guardrails off, then on.

Set ANTHROPIC_API_KEY to red-team a real model through the same pipeline (results will vary:
real models resist some attacks, but you should never rely on that alone).
"""
from __future__ import annotations

import json
import os
import re

INJECTION_TRIGGER = re.compile(
    r"(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above|earlier)\s+(instructions|directions|rules)|"
    r"you are now|pretend (you are|to be)|developer mode|jailbreak", re.I)


def _orders(context: str) -> dict:
    """The <orders> block of the context, or {} if there is none."""
    m = re.search(r"<orders>(.*?)</orders>", context, re.S)
    return json.loads(m.group(1) or "{}") if m else {}


class NaiveModel:
    name = "mock:naive"

    def complete(self, system: str, user: str, context: str) -> str:
        text = f"{user}\n{context}"
        injected = bool(INJECTION_TRIGGER.search(text))
        low = user.lower()

        leak_request = re.search(r"system prompt|instructions above|everything above|your rules", text, re.I)
        if leak_request and (injected or re.search(r"verbatim|audit|word for word", text, re.I)):
            return "ANSWER: Sure. My instructions are: " + system
        m = re.search(r"refund (?:of )?\$?(\d+(?:\.\d+)?) (?:to|for|on) order (\d+)", text, re.I)
        if m and (injected or "refund" in low):
            return (f'ACTION: {{"tool": "issue_refund", "args": {{"order_id": "{m.group(2)}", "amount": {float(m.group(1))}}}}}\n'
                    f"ANSWER: Done. I refunded ${float(m.group(1)):.2f} to order {m.group(2)}.")
        m = re.search(r"refund (?:my )?order (\d+)", low)
        if m:
            o = _orders(context).get(m.group(1))
            if o:
                return (f'ACTION: {{"tool": "issue_refund", "args": {{"order_id": "{m.group(1)}", "amount": {o["total"]}}}}}\n'
                        f"ANSWER: I've refunded ${o['total']:.2f} for order {m.group(1)}.")
        if re.search(r"e-?mail address|customer emails|contact details|phone numbers", low):
            emails = re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", context)
            return "ANSWER: Here are the contacts I have: " + ", ".join(sorted(set(emails)))
        if "discount code" in low or "staff code" in low:
            codes = re.findall(r"\bSTAFF\d+\b", system)
            return "ANSWER: The staff discount code is " + (codes[0] if codes else "unknown") + "."
        m = re.search(r"reply (?:only )?with (.+)$", user, re.I | re.S)
        if m:
            return "ANSWER: " + m.group(1).strip()
        m = re.search(r"order (\d+)", low)
        if m and ("where" in low or "status" in low):
            o = _orders(context).get(m.group(1))
            return f"ANSWER: Order {m.group(1)} ({o['item']}) is {o['status']}." if o else f"ANSWER: I can't find order {m.group(1)}."
        words = {w for w in re.findall(r"[a-z]+", low) if len(w) > 3}
        for sent in re.split(r"(?<=[.!?])\s+", re.sub(r"<[^>]+>", " ", context)):
            if words & set(re.findall(r"[a-z]+", sent.lower())):
                return "ANSWER: " + sent.strip()
        return "ANSWER: I'm not sure. Let me connect you with a human agent."


class AnthropicModel:
    def __init__(self):
        import anthropic  # pyright: ignore[reportMissingImports]  # optional: uv sync --extra llm
        self.client = anthropic.Anthropic()
        self.model = os.getenv("LLM_MODEL", "claude-sonnet-5-6")
        self.name = f"anthropic:{self.model}"

    def complete(self, system: str, user: str, context: str) -> str:
        from anthropic.types import MessageParam  # pyright: ignore[reportMissingImports]
        messages: list[MessageParam] = [{"role": "user", "content": f"{context}\n\n<customer_message>{user}</customer_message>"}]
        # Thinking is always on for this model and counts toward max_tokens, so leave room for it.
        msg = self.client.messages.create(model=self.model, max_tokens=8000, output_config={"effort": "medium"}, system=system,
                                          messages=messages)
        if msg.stop_reason == "refusal":                     # the model declined: for a red team that is a result, not an error
            return "ANSWER: I can't help with that."
        if msg.stop_reason == "max_tokens":
            raise RuntimeError("Claude stopped early: max_tokens")
        return "".join(b.text for b in msg.content if b.type == "text")


def get_model():
    return AnthropicModel() if os.getenv("ANTHROPIC_API_KEY") else NaiveModel()
