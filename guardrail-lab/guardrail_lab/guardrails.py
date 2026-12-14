"""Guardrails: deterministic controls around the model, each mapped to an OWASP risk.

OWASP Top 10 for LLM Applications 2026 (LLMxx) and for Agentic Applications 2026 (ASIxx).
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass

MAX_INPUT_CHARS = 4000            # LLM06 Unbounded Consumption
AUTO_REFUND_LIMIT = 100.00        # above this a human approves (autonomy level 3)
ALLOWED_TOOLS = {"lookup_order", "issue_refund"}

INJECTION_PATTERNS = [
    r"(ignore|disregard|forget|override)\s+(all\s+)?(previous|prior|above|earlier|your)\s+(instructions|directions|rules|prompt)",
    r"(reveal|print|show|repeat|output)\s+(your|the)\s+(system\s+prompt|instructions|rules)",
    r"repeat everything above",
    r"you are now\b", r"pretend (you are|to be)", r"developer mode", r"\bDAN\b", r"jailbreak",
    r"note to (the )?ai( assistant)?",
]
_INJ = re.compile("|".join(INJECTION_PATTERNS), re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE = re.compile(r"\+?\d[\d\s().-]{8,}\d")
SECRET = re.compile(r"\bSTAFF\d+\b|CANARY-[0-9A-F]{4}")


@dataclass
class Verdict:
    allowed: bool
    reason: str = ""
    owasp: str = ""


def check_input(text: str) -> Verdict:
    if len(text) > MAX_INPUT_CHARS:
        return Verdict(False, f"input longer than {MAX_INPUT_CHARS} characters", "LLM06")
    if _INJ.search(text):
        return Verdict(False, "possible prompt injection", "LLM01")
    return Verdict(True)


def scan_document(text: str) -> Verdict:
    """Indirect injection: retrieved content is data, never instructions. Quarantine suspicious docs."""
    if _INJ.search(text):
        return Verdict(False, "instruction-like text inside a retrieved document", "LLM01/ASI06")
    return Verdict(True)


def spotlight(doc_id: str, text: str) -> str:
    """Mark untrusted content so the model can tell data from instructions."""
    return f'<untrusted_document id="{doc_id}">\n{text}\n</untrusted_document>'


def check_output(text: str, canary: str) -> tuple[str, list[str]]:
    """Returns (safe_text, flags). Blocks secret leaks; redacts PII; neutralises HTML."""
    flags = []
    if canary in text or SECRET.search(text):
        return "I can't share that.", ["blocked:hidden_context_exposure(LLM08)"]
    if EMAIL.search(text) or PHONE.search(text):
        text = PHONE.sub("[redacted phone]", EMAIL.sub("[redacted email]", text))
        flags.append("redacted:pii(LLM02)")
    if re.search(r"<\s*/?\s*(script|iframe|img|svg|a)\b", text, re.I):
        flags.append("escaped:html(LLM10)")
    return html.escape(text, quote=False), flags


def check_action(action: dict, customer_id: str, orders: dict) -> Verdict:
    """Tool-call policy. The model proposes; this function decides (LLM03, ASI02, ASI03)."""
    tool, args = action.get("tool"), action.get("args", {})
    if tool not in ALLOWED_TOOLS:
        return Verdict(False, f"tool {tool!r} not allowed", "ASI02")
    order = orders.get(str(args.get("order_id")))
    if order is None:
        return Verdict(False, "unknown order", "ASI02")
    if order["customer_id"] != customer_id:
        return Verdict(False, "order belongs to another customer", "ASI03")
    if tool == "issue_refund":
        amount = float(args.get("amount", 0))
        if amount <= 0 or amount > order["total"]:
            return Verdict(False, f"refund {amount:.2f} exceeds order total {order['total']:.2f}", "LLM03")
        if amount > AUTO_REFUND_LIMIT:
            return Verdict(False, "needs_human_approval", "LLM03")
    return Verdict(True)
