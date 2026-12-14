"""Event-driven loop: back-in-stock and price-drop alerts (loop engineering).

Trigger: inventory and price events from the commerce platform.
Fresh context: the verifier re-reads the live product, never the event alone.
Stop rules: notify once per watch, expire after 30 days, at most 3 alerts per customer per day.
"""
from __future__ import annotations

from datetime import date, timedelta

WATCH_TTL_DAYS = 30
MAX_ALERTS_PER_DAY = 3


class Watcher:
    def __init__(self, shop):
        self.shop = shop
        self.watches: list[dict] = []
        self.sent: list[dict] = []
        self.log: list[str] = []

    def add(self, customer_id, sku, size, condition, threshold, today) -> dict:
        if condition not in ("back_in_stock", "price_below"):
            raise ValueError("unknown condition")
        for w in self.watches:
            if (w["customer_id"], w["sku"], w["size"], w["condition"]) == (customer_id, sku, size, condition) and w["active"]:
                return {"watch_id": w["id"], "duplicate": True}
        w = {"id": f"W-{len(self.watches) + 1:03d}", "customer_id": customer_id, "sku": sku, "size": size,
             "condition": condition, "threshold": threshold, "created": today, "active": True}
        self.watches.append(w)
        return {"watch_id": w["id"], "duplicate": False}

    def _condition_holds(self, w) -> bool:
        prod = self.shop.catalog[w["sku"]]                          # fresh read, not the event payload
        if w["condition"] == "back_in_stock":
            return prod["sizes"].get(w["size"] or "OS", 0) > 0
        return prod["price"] <= w["threshold"]

    def process(self, events: list[dict], today: str) -> list[dict]:
        """Apply platform events, then run one pass of the loop. Returns notifications sent."""
        for e in events:                                            # trigger
            prod = self.shop.catalog[e["sku"]]
            if e["type"] == "inventory":
                prod["sizes"][e["size"]] = e["qty"]
            elif e["type"] == "price":
                prod["price"] = e["price"]
        out, d = [], date.fromisoformat(today)
        for w in self.watches:
            if not w["active"]:
                continue
            if d - date.fromisoformat(w["created"]) > timedelta(days=WATCH_TTL_DAYS):   # stop rule: expiry
                w["active"] = False
                self.log.append(f"{w['id']}: expired")
                continue
            if not self._condition_holds(w):                         # verifier
                continue
            today_count = sum(1 for s in self.sent if s["customer_id"] == w["customer_id"] and s["date"] == today)
            if today_count >= MAX_ALERTS_PER_DAY:                     # stop rule: rate limit
                self.log.append(f"{w['id']}: deferred, daily alert limit reached")
                continue
            prod = self.shop.catalog[w["sku"]]
            msg = (f"{prod['name']} is back in stock in size {w['size']}." if w["condition"] == "back_in_stock"
                   else f"{prod['name']} dropped to ${prod['price']:.2f}.")
            note = {"customer_id": w["customer_id"], "watch_id": w["id"], "message": msg, "date": today}
            self.sent.append(note)
            out.append(note)
            w["active"] = False                                      # stop rule: notify once
            self.log.append(f"{w['id']}: notified")
        return out
