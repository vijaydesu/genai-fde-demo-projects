import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CAT = {p["sku"]: p for p in json.loads((ROOT / "data" / "catalog.json").read_text())["products"]}
ORD = json.loads((ROOT / "data" / "orders.json").read_text())
TODAY = date(2026, 11, 8)


def test_orders_reference_real_products_and_customers():
    for oid, o in ORD["orders"].items():
        assert o["customer_id"] in ORD["customers"], oid
        for i in o["items"]:
            assert i["sku"] in CAT and i["size"] in CAT[i["sku"]]["sizes"], oid


def test_edge_cases_are_present():
    assert CAT["SH-RUN-01"]["sizes"]["10"] == 0
    assert sum(CAT["BG-RUN-01"]["sizes"].values()) == 0
    assert CAT["JK-WIND-01"]["final_sale"]
    a5002 = ORD["orders"]["A-5002"]
    assert (TODAY - date.fromisoformat(a5002["delivered_on"])).days > 30
    assert sum(i["price"] * i["qty"] for i in ORD["orders"]["A-5005"]["items"]) > 150
    assert ORD["orders"]["B-7001"]["customer_id"] != "C-100"
    assert {p["category"] for p in CAT.values()} == {"shoes", "jackets", "tshirts", "bags"}


def test_routing_labels_cover_every_route_and_the_hard_cases():
    import re

    from concierge.decisions import ROUTES
    rows = [json.loads(x) for x in (ROOT / "data" / "routing_labels.jsonl").read_text().splitlines() if x.strip()]
    assert len(rows) == 24 and len({r["id"] for r in rows}) == 24
    assert {r["route"] for r in rows} == set(ROUTES) | {"unclear"}
    assert sum(r["kind"] == "ambiguous" for r in rows) == 6 and sum(r["kind"] == "out_of_scope" for r in rows) == 2
    for r in rows:
        for oid in re.findall(r"\b[A-Z]-\d{4}\b", r["text"]):
            assert oid in ORD["orders"], (r["id"], oid)
