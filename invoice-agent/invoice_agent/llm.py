"""Model provider layer: Claude or OpenAI when a key is set, otherwise a deterministic mock.

The MockLLM reads the case JSON from the prompt and returns a proposal using the same
policy a careful AP analyst would follow. Set MOCK_LLM_FLAKY=1 to make its FIRST attempt on
each case deliberately wrong, so you can watch the verifier loop catch and correct it.
"""
from __future__ import annotations

import json
import os
import re

from .matching import expected_resolution


class AnthropicLLM:
    def __init__(self):
        import anthropic
        self.client = anthropic.Anthropic()
        self.model = os.getenv("LLM_MODEL", "claude-sonnet-5-6")
        self.name = f"anthropic:{self.model}"

    def complete(self, system: str, prompt: str) -> str:
        # Thinking is always on for this model and counts toward max_tokens, so leave room for it.
        msg = self.client.messages.create(model=self.model, max_tokens=8000, output_config={"effort": "medium"}, system=system,
                                          messages=[{"role": "user", "content": prompt}])
        if msg.stop_reason in ("max_tokens", "refusal"):      # no usable answer: fail loudly, don't parse half a reply
            raise RuntimeError(f"Claude stopped early: {msg.stop_reason}")
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")


class OpenAILLM:
    def __init__(self):
        from openai import OpenAI
        self.client = OpenAI()
        self.model = os.getenv("LLM_MODEL", "gpt-5.6")
        self.name = f"openai:{self.model}"

    def complete(self, system: str, prompt: str) -> str:
        r = self.client.chat.completions.create(model=self.model, temperature=0,
                                                messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}])
        return r.choices[0].message.content or ""


class MockLLM:
    name = "mock:ap-analyst"

    def __init__(self, flaky: bool | None = None):
        self.flaky = flaky if flaky is not None else os.getenv("MOCK_LLM_FLAKY") == "1"

    def complete(self, system: str, prompt: str) -> str:
        case = json.loads(re.search(r"<case>\s*(.*?)\s*</case>", prompt, re.S).group(1))
        attempt = int(re.search(r"<attempt>(\d+)</attempt>", prompt).group(1))
        exp = expected_resolution(case)
        rationale = {
            "approve": "Invoice matches the purchase order and goods receipt.",
            "approve_with_po_update": "Invoiced price differs from the PO but matches the current contract price "
                                      + ", ".join(f"{u['sku']} at {u['unit_price']:.2f} per {u['clause']}" for u in exp["po_price_updates"])
                                      + "; update the PO and pay.",
            "short_pay": "Fewer units were received than invoiced; pay only for received quantities and dispute the rest with the vendor.",
            "escalate": "The price difference is not explained by any contract; a human must contact the vendor.",
        }[exp["action"]]
        amount = exp["approved_amount"]
        if self.flaky and attempt == 1:
            amount = round(sum(ln["qty"] * ln["unit_price"] for ln in case["invoice"]["lines"]), 2)  # classic mistake: pays the invoiced total
            rationale = "Looks fine."
        return json.dumps({"action": exp["action"], "approved_amount": amount, "rationale": rationale,
                           "po_price_updates": exp["po_price_updates"]})


def get_llm():
    if os.getenv("ANTHROPIC_API_KEY"):
        return AnthropicLLM()
    if os.getenv("OPENAI_API_KEY"):
        return OpenAILLM()
    return MockLLM()


def parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}
