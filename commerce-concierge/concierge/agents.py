"""Specialist agents. Each one has an AgentCard, verifies every incoming envelope, and owns
one slice of the business: catalog, cart, orders, returns, watches.

Business rules live here in plain code. The router decides WHICH agent; the agent decides WHAT
is allowed.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .messages import AgentCard, Envelope, verify

DATA = Path(__file__).resolve().parent.parent / "data"
AUTO_REFUND_LIMIT = 150.0
RETURN_WINDOW_DAYS = 30


class Shop:
    """In-memory copy of catalog and orders: stands in for the commerce platform's APIs."""

    def __init__(self):
        self.catalog = {p["sku"]: p for p in json.loads((DATA / "catalog.json").read_text())["products"]}
        orders = json.loads((DATA / "orders.json").read_text())
        self.orders = orders["orders"]
        self.carts: dict[str, list[dict]] = {}
        self.rmas: list[dict] = []

    @property
    def brands(self) -> list[str]:
        return sorted({p["brand"] for p in self.catalog.values()})

    @property
    def tags(self) -> list[str]:
        return sorted({t for p in self.catalog.values() for t in p["tags"]})


class Agent:
    card: AgentCard

    def __init__(self, shop: Shop, key: bytes):
        self.shop, self.key = shop, key

    def receive(self, env: Envelope) -> dict:
        verify(env, self.key, self.card)  # raises MessageRejected
        return self.handle(env.intent, env.payload)

    def handle(self, intent: str, p: dict) -> dict:  # pragma: no cover
        raise NotImplementedError


def size_for(product: dict, query_size: str | None, prefs: dict) -> str | None:
    if query_size:
        return query_size
    if product["category"] == "shoes":
        return prefs.get("shoe_size")
    if product["category"] in ("jackets", "tshirts"):
        return prefs.get("apparel_size")
    return "OS"


class CatalogAgent(Agent):
    card = AgentCard("catalog", "Searches products with hard filters and ranks by fit", ["product_search"])

    def handle(self, intent, p):
        q, prefs = p["query"], p.get("prefs", {})
        max_price = q.get("max_price") or prefs.get("budget")
        matches, out_of_stock = [], []
        for prod in self.shop.catalog.values():
            if q.get("category") and prod["category"] != q["category"]:
                continue
            if max_price and prod["price"] > max_price:
                continue
            if q.get("color") and prod["color"] != q["color"]:
                continue
            if q.get("brand") and prod["brand"] != q["brand"]:
                continue
            if q.get("keywords") and not set(q["keywords"]) & set(prod["tags"]):
                continue
            size = size_for(prod, q.get("size"), prefs)
            stock = prod["sizes"].get(size, 0) if size else sum(prod["sizes"].values())
            score = len(set(q.get("keywords", [])) & set(prod["tags"])) + (1.0 if prod["brand"] in prefs.get("favorite_brands", []) else 0)
            row = {"sku": prod["sku"], "name": prod["name"], "price": prod["price"], "size": size, "stock": stock, "score": score}
            (matches if stock > 0 else out_of_stock).append(row)
        def rank(r):
            return (-r["score"], r["price"])
        return {"results": sorted(matches, key=rank)[:3], "out_of_stock": sorted(out_of_stock, key=rank)[:3]}


class CartAgent(Agent):
    card = AgentCard("cart", "Adds items to a cart after a stock check", ["add_to_cart"])

    def handle(self, intent, p):
        prod = self.shop.catalog.get(p["sku"])
        if not prod:
            return {"ok": False, "error": "unknown product"}
        size = p.get("size")
        if not size:
            return {"ok": False, "error": "size needed", "sizes": [s for s, n in prod["sizes"].items() if n > 0]}
        if prod["sizes"].get(size, 0) < p.get("qty", 1):
            return {"ok": False, "error": f"size {size} is out of stock"}
        cart = self.shop.carts.setdefault(p["customer_id"], [])
        cart.append({"sku": prod["sku"], "name": prod["name"], "size": size, "qty": p.get("qty", 1), "price": prod["price"]})
        return {"ok": True, "cart": cart, "total": round(sum(i["price"] * i["qty"] for i in cart), 2)}


class OrderAgent(Agent):
    card = AgentCard("orders", "Reports order status for the signed-in customer only", ["order_status"])

    def handle(self, intent, p):
        o = self.shop.orders.get(p.get("order_id") or "")
        if not o or o["customer_id"] != p["customer_id"]:  # same answer for "missing" and "not yours": no enumeration
            return {"ok": False, "error": "I can't find that order on your account."}
        return {"ok": True, "order_id": p["order_id"], "status": o["status"], "eta": o.get("eta"), "delivered_on": o.get("delivered_on")}


class ReturnsAgent(Agent):
    card = AgentCard("returns", "Checks return eligibility and opens return authorisations", ["start_return"])

    def handle(self, intent, p):
        o = self.shop.orders.get(p.get("order_id") or "")
        if not o or o["customer_id"] != p["customer_id"]:
            return {"ok": False, "error": "I can't find that order on your account."}
        if o["status"] != "delivered":
            return {"ok": False, "error": "This order hasn't been delivered yet, so it can't be returned."}
        age = (date.fromisoformat(p["today"]) - date.fromisoformat(o["delivered_on"])).days
        if age > RETURN_WINDOW_DAYS:
            return {"ok": False, "error": f"This order was delivered {age} days ago; the return window is {RETURN_WINDOW_DAYS} days."}
        if any(self.shop.catalog[i["sku"]]["final_sale"] for i in o["items"]):
            return {"ok": False, "error": "Final-sale items can't be returned."}
        amount = round(sum(i["price"] * i["qty"] for i in o["items"]), 2)
        status = "approved" if amount <= AUTO_REFUND_LIMIT else "pending_review"   # autonomy level 4 vs 3
        rma = {"rma_id": f"RMA-{len(self.shop.rmas) + 1:04d}", "order_id": p["order_id"], "amount": amount, "status": status}
        self.shop.rmas.append(rma)
        return {"ok": True, **rma}


class WatchAgent(Agent):
    card = AgentCard("watches", "Registers back-in-stock and price-drop watches", ["watch_item"])

    def __init__(self, shop, key, watcher):
        super().__init__(shop, key)
        self.watcher = watcher

    def handle(self, intent, p):
        return {"ok": True, **self.watcher.add(p["customer_id"], p["sku"], p.get("size"), p["condition"], p.get("threshold"), p["today"])}
