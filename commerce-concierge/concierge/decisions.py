"""Typed decisions: routing and query extraction return typed values with a confidence,
never free text your code has to parse and hope about.

* MockDecider  - offline, deterministic keyword scorer with a softmax, so tests and evals run anywhere.
* LLMDecider   - Claude (ANTHROPIC_API_KEY) asked for JSON that is validated against the same types.
A decision model such as TypeSafe AI's Jev fits behind the same `choose()` interface.
"""
from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass, field
from typing import Optional

from pydantic import BaseModel, ValidationError

ROUTES: dict[str, list[str]] = {
    "product_search": ["find", "looking", "show", "recommend", "need", "want", "search", "any", "shoe", "shoes", "sneaker",
                       "boot", "jacket", "tee", "shirt", "bag", "backpack", "under", "cheap", "running", "hiking", "rain"],
    "add_to_cart": ["add", "cart", "buy", "take", "order it", "purchase", "first one", "second one", "that one"],
    "order_status": ["where", "track", "status", "arrive", "shipped", "delivery", "when will"],
    "start_return": ["return", "refund", "send back", "send it back", "doesn't fit", "too small", "too big"],
    "watch_item": ["notify", "alert", "back in stock", "tell me when", "let me know when", "price drop", "restock"],
    "preferences": ["i wear", "my size", "i prefer", "i like", "i love", "my budget", "remember"],
}
CATEGORY_WORDS = {"shoes": ["shoe", "shoes", "sneaker", "sneakers", "boot", "boots", "trainers"],
                  "jackets": ["jacket", "jackets", "coat", "windbreaker", "parka"],
                  "tshirts": ["tee", "tees", "t-shirt", "tshirt", "shirt"],
                  "bags": ["bag", "backpack", "daypack", "pack", "vest"]}
COLORS = ["black", "white", "blue", "grey", "brown", "yellow", "green", "red"]


@dataclass
class Decision:
    value: str
    confidence: float
    distribution: dict[str, float] = field(default_factory=dict)


class ProductQuery(BaseModel):
    category: Optional[str] = None
    max_price: Optional[float] = None
    size: Optional[str] = None
    color: Optional[str] = None
    brand: Optional[str] = None
    keywords: list[str] = []


class MockDecider:
    name = "mock:keyword-decider"

    def __init__(self, brands: list[str], tags: list[str]):
        self.brands, self.tags = brands, tags

    def choose(self, text: str, options: dict[str, list[str]], temperature: float = 0.6) -> Decision:
        low = f" {text.lower()} "
        scores = {opt: sum(1.0 for kw in kws if re.search(rf"\b{re.escape(kw)}\b", low)) for opt, kws in options.items()}
        if re.search(r"\b[A-Z]-\d{4}\b", text):           # an order id points to order status or a return
            key = "start_return" if scores.get("start_return") else "order_status"
            scores[key] = scores.get(key, 0) + 0.5
        if max(scores.values()) == 0:
            return Decision("unclear", 0.0, {k: 0.0 for k in scores})
        exps = {k: math.exp(v / temperature) for k, v in scores.items()}
        z = sum(exps.values())
        dist = {k: round(v / z, 3) for k, v in exps.items()}
        best = max(dist, key=dist.get)
        return Decision(best, dist[best], dist)

    def extract_query(self, text: str) -> ProductQuery:
        low = text.lower()
        q = ProductQuery()
        for cat, words in CATEGORY_WORDS.items():
            if any(re.search(rf"\b{w}\b", low) for w in words):
                q.category = cat
                break
        m = re.search(r"(?:under|below|less than|max|up to)\s*\$?\s*(\d+(?:\.\d+)?)", low)
        if m:
            q.max_price = float(m.group(1))
        m = re.search(r"\bsize\s*([0-9]{1,2}|xs|s|m|l|xl)\b", low)
        if m:
            q.size = m.group(1).upper()
        q.color = next((c for c in COLORS if re.search(rf"\b{c}\b", low)), None)
        q.brand = next((b for b in self.brands if re.search(rf"\b{b.lower()}\b", low)), None)
        q.keywords = [t for t in self.tags if re.search(rf"\b{t}\b", low)]
        return q


class LLMDecider(MockDecider):
    """Same interface, backed by Claude. Output is validated; invalid output falls back to 'unclear'."""

    def __init__(self, brands, tags):
        super().__init__(brands, tags)
        import anthropic
        self.client = anthropic.Anthropic()
        self.model = os.getenv("LLM_MODEL", "claude-sonnet-5-6")
        self.name = f"anthropic:{self.model}"

    def _json(self, prompt: str) -> dict:
        # Thinking is always on for this model and counts toward max_tokens, so leave room for it.
        msg = self.client.messages.create(model=self.model, max_tokens=4000, output_config={"effort": "low"},
                                          messages=[{"role": "user", "content": prompt}])
        if msg.stop_reason == "max_tokens":
            raise RuntimeError("Claude stopped early: max_tokens")
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        m = re.search(r"\{.*\}", text, re.S)
        return json.loads(m.group(0)) if m else {}

    def choose(self, text, options, temperature=0.6) -> Decision:
        data = self._json(f"Classify the shopper message into exactly one of {list(options)}. "
                          f'Reply JSON {{"value": "...", "confidence": 0.0-1.0}}.\nMessage: {text}')
        if data.get("value") not in options:
            return Decision("unclear", 0.0)
        return Decision(data["value"], float(data.get("confidence", 0)))

    def extract_query(self, text) -> ProductQuery:
        data = self._json("Extract a product query as JSON with keys category (shoes|jackets|tshirts|bags|null), "
                          "max_price, size, color, brand, keywords (list). Message: " + text)
        try:
            return ProductQuery(**data)
        except ValidationError:
            return super().extract_query(text)


def get_decider(brands: list[str], tags: list[str]):
    return LLMDecider(brands, tags) if os.getenv("ANTHROPIC_API_KEY") else MockDecider(brands, tags)
