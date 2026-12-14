import json
from pathlib import Path

from invoice_agent.matching import expected_resolution, line_total, three_way_match

SEED = json.loads((Path(__file__).resolve().parent.parent / "data" / "seed.json").read_text())


def test_referential_integrity():
    for inv_id, inv in SEED["invoices"].items():
        assert inv["vendor_id"] in SEED["vendors"], inv_id
        if inv["po_id"]:
            assert inv["po_id"] in SEED["purchase_orders"] and inv["po_id"] in SEED["goods_receipts"], inv_id
    for c in SEED["contracts"]:
        assert c["vendor_id"] in SEED["vendors"]


def test_every_graph_path_has_an_invoice():
    paths = set()
    for inv_id, inv in SEED["invoices"].items():
        if not inv["po_id"]:
            paths.add("escalate"); continue
        dup = [i for i, o in SEED["invoices"].items() if i != inv_id and o["vendor_invoice_no"] == inv["vendor_invoice_no"]]
        po, gr = SEED["purchase_orders"][inv["po_id"]], SEED["goods_receipts"][inv["po_id"]]
        issues = three_way_match(inv, po, gr)
        if dup and inv_id > min(dup):
            paths.add("duplicate"); continue
        if not issues:
            paths.add("auto_post" if line_total(inv["lines"]) <= 5000 else "approval"); continue
        prices = {c["sku"]: c for c in SEED["contracts"] if c["vendor_id"] == inv["vendor_id"] and c["effective_from"] <= inv["date"]}
        latest = {s: max((c for c in SEED["contracts"] if c["sku"] == s and c["effective_from"] <= inv["date"]), key=lambda c: c["effective_from"]) for s in prices}
        paths.add(expected_resolution({"invoice": inv, "po": po, "receipt": gr, "contract_prices": latest})["action"])
    assert {"auto_post", "approve_with_po_update", "short_pay", "escalate", "duplicate"} <= paths
