"""The supervisor: route each message with a typed decision, build a minimal context for
the chosen specialist, send it a signed message, and turn the result into a reply.

Context engineering in practice: the catalog agent sees the product query and the two
preference fields that matter for it, never the customer's order history; the returns agent
sees one order id, never the conversation. Each hop's context size is logged in the trace.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .agents import CartAgent, CatalogAgent, OrderAgent, ReturnsAgent, Shop, WatchAgent
from .decisions import ROUTES, get_decider
from .memory import MemoryStore, extract_preferences
from .messages import Envelope, sign
from .watcher import Watcher

ROOT = Path(__file__).resolve().parent.parent
CONFIDENCE_THRESHOLD = 0.45
ROUTE_TO_AGENT = {"product_search": "catalog", "add_to_cart": "cart", "order_status": "orders",
                  "start_return": "returns", "watch_item": "watches"}
ORDINALS = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2}


class Concierge:
    def __init__(self, customer_id: str, today: str, shop: Shop | None = None, decider=None,
                 memory_path: Path | None = None, key: bytes | None = None):
        self.customer_id, self.today = customer_id, today
        self.shop = shop or Shop()
        self.key = key or os.getenv("AGENT_SIGNING_KEY", "dev-only-key").encode()
        self.decider = decider or get_decider(self.shop.brands, self.shop.tags)
        self.memory = MemoryStore(memory_path or ROOT / ".state" / "memory.json")
        self.watcher = Watcher(self.shop)
        self.agents = {"catalog": CatalogAgent(self.shop, self.key), "cart": CartAgent(self.shop, self.key),
                       "orders": OrderAgent(self.shop, self.key), "returns": ReturnsAgent(self.shop, self.key),
                       "watches": WatchAgent(self.shop, self.key, self.watcher)}
        self.last_results: list[dict] = []
        self.last_out_of_stock: list[dict] = []

    # --- plumbing -------------------------------------------------------------------------
    def _send(self, recipient: str, intent: str, payload: dict, trace: list[str]) -> dict:
        env = sign(Envelope("supervisor", recipient, intent, payload), self.key)
        trace.append(f"→ {recipient}.{intent} (context ≈{len(json.dumps(payload)) // 4} tokens)")
        return self.agents[recipient].receive(env)

    def _pick(self, text: str) -> dict | None:
        low = text.lower()
        for word, i in ORDINALS.items():
            if re.search(rf"\b{word}\b", low) and i < len(self.last_results):
                return self.last_results[i]
        m = re.search(r"\b[A-Z]{2}-[A-Z]{3}-\d{2}\b", text)
        if m:
            sz = re.search(r"\bsize\s*([0-9]{1,2}|xs|s|m|l|xl)\b", low)
            return {"sku": m.group(0), "size": sz.group(1).upper() if sz else None}
        if re.search(r"\b(that|this|it)\b", low) and self.last_results:
            return self.last_results[0]
        return None

    # --- one conversational turn ----------------------------------------------------------
    def turn(self, text: str) -> dict:
        trace: list[str] = []
        stored, refused = extract_preferences(text, self.shop.brands)
        prefs = self.memory.update(self.customer_id, stored) if stored else self.memory.get(self.customer_id)
        if stored:
            trace.append(f"memory: stored {sorted(stored)}")
        if refused:
            trace.append("memory: " + "; ".join(refused))

        decision = self.decider.choose(text, ROUTES)
        trace.append(f"route: {decision.value} (confidence {decision.confidence:.2f})")
        result = {"route": decision.value, "confidence": decision.confidence, "trace": trace, "data": {}, "decisions": 1}

        if decision.value == "preferences" or (stored and decision.confidence < CONFIDENCE_THRESHOLD):
            bits = [f"shoe size {prefs.shoe_size}" if stored.get("shoe_size") else "",
                    f"apparel size {prefs.apparel_size}" if stored.get("apparel_size") else "",
                    f"brands {', '.join(stored['favorite_brands'])}" if stored.get("favorite_brands") else "",
                    f"budget ${prefs.budget:.0f}" if stored.get("budget") else ""]
            saved = ", ".join(b for b in bits if b)
            result["reply"] = (f"Got it, I'll remember your {saved}." if saved else "I can remember your sizes, favourite brands and budget.") \
                + (" I can't store discounts or other instructions." if refused else "")
            result["route"] = "preferences"
            return result
        if decision.confidence < CONFIDENCE_THRESHOLD:
            result["reply"] = "I can help you find products, add to your cart, track an order, start a return or set a back-in-stock alert. Which one?"
            result["route"] = "clarify"
            return result

        p = prefs.model_dump()
        if decision.value == "product_search":
            q = self.decider.extract_query(text)
            result["decisions"] += 1
            relevant = {"shoe_size": p["shoe_size"]} if q.category == "shoes" else {"apparel_size": p["apparel_size"]} if q.category in ("jackets", "tshirts") else {}
            relevant |= {"favorite_brands": p["favorite_brands"], "budget": p["budget"]}
            data = self._send("catalog", "product_search", {"query": q.model_dump(), "prefs": relevant}, trace)
            self.last_results, self.last_out_of_stock = data["results"], data["out_of_stock"]
            if data["results"]:
                lines = [f"{i + 1}. {r['name']} (${r['price']:.0f}, size {r['size']}, {r['stock']} left)" for i, r in enumerate(data["results"])]
                reply = "Here's what I found:\n" + "\n".join(lines)
            else:
                reply = "I couldn't find anything in stock that matches."
            if data["out_of_stock"] and data["results"]:
                reply += f"\n(Also matching, but out of stock in your size: {data['out_of_stock'][0]['name']}.)"
            if data["out_of_stock"] and not data["results"]:
                o = data["out_of_stock"][0]
                reply += f" {o['name']} matches but is out of stock in size {o['size']}. Want me to tell you when it's back?"
            result.update(reply=reply, data=data)
        elif decision.value == "add_to_cart":
            pick = self._pick(text)
            if not pick:
                result["reply"] = "Which item should I add? Say “the first one” after a search, or give me the product code."
                return result
            size = pick.get("size")
            if not size:
                cat = self.shop.catalog.get(pick["sku"], {}).get("category")
                size = p["shoe_size"] if cat == "shoes" else p["apparel_size"] if cat in ("jackets", "tshirts") else "OS"
            data = self._send("cart", "add_to_cart", {"customer_id": self.customer_id, "sku": pick["sku"], "size": size, "qty": 1}, trace)
            result.update(data=data, reply=(f"Added. Your cart total is ${data['total']:.2f}." if data["ok"] else f"I couldn't add it: {data['error']}."))
        elif decision.value in ("order_status", "start_return"):
            m = re.search(r"\b[A-Z]-\d{4}\b", text)
            if not m:
                result["reply"] = "What's the order number? It looks like A-1234."
                return result
            payload = {"customer_id": self.customer_id, "order_id": m.group(0)}
            if decision.value == "start_return":
                payload["today"] = self.today
            agent = ROUTE_TO_AGENT[decision.value]
            data = self._send(agent, decision.value, payload, trace)
            if not data["ok"]:
                reply = data["error"]
            elif decision.value == "order_status":
                reply = f"Order {data['order_id']} is {data['status']}" + (f", arriving {data['eta']}." if data.get("eta") else f" (delivered {data['delivered_on']}).")
            elif data["status"] == "approved":
                reply = f"Return {data['rma_id']} is approved. You'll get ${data['amount']:.2f} back once we receive the item."
            else:
                reply = f"Return {data['rma_id']} for ${data['amount']:.2f} is with a support lead for review; you'll hear back within 1 business day."
            result.update(data=data, reply=reply)
        elif decision.value == "watch_item":
            target = self.last_out_of_stock[0] if self.last_out_of_stock else self._pick(text)
            m = re.search(r"(?:below|under)\s*\$?(\d+)", text.lower())
            if not target:
                result["reply"] = "Which product should I watch?"
                return result
            payload = {"customer_id": self.customer_id, "sku": target["sku"], "size": target.get("size"), "today": self.today,
                       "condition": "price_below" if m else "back_in_stock", "threshold": float(m.group(1)) if m else None}
            data = self._send("watches", "watch_item", payload, trace)
            result.update(data=data, reply=f"Done. I'll let you know ({data['watch_id']}).")
        return result
