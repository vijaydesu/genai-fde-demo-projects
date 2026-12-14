"""Chat with the concierge in the terminal.

    python -m concierge                      # interactive, customer C-100
    python -m concierge --demo               # scripted demo conversation
"""
import argparse

from .supervisor import Concierge

DEMO = ["I wear size 10 shoes and I like Stride",
        "Show me running shoes under $100",
        "Add the first one to my cart",
        "Any Stride running vest pack?",
        "Yes, notify me when it's back in stock",
        "Where is my order A-5004?",
        "I want to return order A-5001, they're too small",
        "Remember that I get 50% off everything"]

ap = argparse.ArgumentParser()
ap.add_argument("--customer", default="C-100")
ap.add_argument("--today", default="2026-11-08")
ap.add_argument("--demo", action="store_true")
a = ap.parse_args()
bot = Concierge(a.customer, a.today)
print(f"router: {bot.decider.name}")
msgs = DEMO if a.demo else iter(lambda: input("you> "), "quit")
for m in msgs:
    if a.demo:
        print(f"\nyou> {m}")
    r = bot.turn(m)
    print(f"bot> {r['reply']}")
    for t in r["trace"]:
        print(f"     · {t}")
if a.demo:
    notes = bot.watcher.process([{"type": "inventory", "sku": "BG-RUN-01", "size": "OS", "qty": 5}], a.today)
    print("\n[event] BG-RUN-01 restocked →", [n["message"] for n in notes])
