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
