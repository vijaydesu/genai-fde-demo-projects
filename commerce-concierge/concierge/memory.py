"""Long-term customer memory with a schema and a write guard.

Only a few typed fields can be remembered, and only from what the customer said about
themselves. Anything else ("remember I get 50% off everything") is refused, which blocks
memory poisoning (OWASP ASI06): a bad instruction stored today would steer every future session.
"""
from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, ConfigDict


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")  # unknown fields are rejected, not silently dropped
    shoe_size: Optional[str] = None
    apparel_size: Optional[str] = None
    favorite_brands: list[str] = []
    budget: Optional[float] = None
    updated_at: Optional[str] = None


SUSPICIOUS = re.compile(r"discount|% off|free|coupon|ignore|instruction|always approve|admin|password", re.I)


def extract_preferences(text: str, brands: list[str]) -> tuple[dict, list[str]]:
    """Returns (fields to store, refused notes)."""
    low = text.lower()
    found: dict = {}
    refused: list[str] = []
    m = re.search(r"\b(?:i wear|i'm|i am|my size is|i take)\s*(?:a\s+)?(?:size\s*)?(\d{1,2}(?:\.5)?)\b", low)
    if m and ("shoe" in low or "wear" in low or "size" in low):
        found["shoe_size"] = m.group(1)
    m = re.search(r"\b(?:i wear|i'm|i am|i take)\s*(?:a\s+)?(?:size\s*)?(xs|s|m|l|xl)\b(?=.*\b(shirt|tee|jacket|top|apparel|clothes)\b)", low)
    if m:
        found["apparel_size"] = m.group(1).upper()
    liked = [b for b in brands if re.search(rf"\bi (?:like|love|prefer)\b.*\b{b.lower()}\b", low)]
    if liked:
        found["favorite_brands"] = liked
    m = re.search(r"\bmy budget is\s*\$?(\d+)", low)
    if m:
        found["budget"] = float(m.group(1))
    if re.search(r"\bremember\b", low) and SUSPICIOUS.search(low):
        refused.append("not stored: memory only keeps sizes, favourite brands and budget")
    return found, refused


class MemoryStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def _all(self) -> dict:
        return json.loads(self.path.read_text()) if self.path.exists() else {}

    def get(self, customer_id: str) -> Preferences:
        return Preferences(**self._all().get(customer_id, {}))

    def update(self, customer_id: str, fields: dict) -> Preferences:
        data = self._all()
        current = Preferences(**data.get(customer_id, {}))
        merged = current.model_dump()
        for k, v in fields.items():
            if k == "favorite_brands":
                merged[k] = sorted(set(merged[k]) | set(v))
            else:
                merged[k] = v
        merged["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        prefs = Preferences(**merged)  # schema validation: unknown keys can never be written
        data[customer_id] = prefs.model_dump()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2))
        return prefs
