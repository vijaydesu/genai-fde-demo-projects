"""Deterministic business logic: three-way match and proposal verification.

Rule of thumb for agents that touch money: the LLM may investigate and explain,
but code computes and checks every amount.
"""
from __future__ import annotations


def line_total(lines: list[dict]) -> float:
    return round(sum(ln["qty"] * ln["unit_price"] for ln in lines), 2)


def three_way_match(invoice: dict, po: dict, receipt: dict) -> list[dict]:
    """Compare invoice vs purchase order (price, qty) vs goods receipt (qty)."""
    po_lines = {ln["sku"]: ln for ln in po.get("lines", [])}
    rec = {ln["sku"]: ln["qty"] for ln in receipt.get("lines", [])}
    issues = []
    for line in invoice["lines"]:
        sku = line["sku"]
        if sku not in po_lines:
            issues.append({"sku": sku, "type": "not_on_po"})
            continue
        if abs(line["unit_price"] - po_lines[sku]["unit_price"]) > 0.005:
            issues.append({"sku": sku, "type": "price", "invoiced": line["unit_price"], "po": po_lines[sku]["unit_price"]})
        if line["qty"] > rec.get(sku, 0):
            issues.append({"sku": sku, "type": "quantity", "invoiced": line["qty"], "received": rec.get(sku, 0)})
    return issues


def expected_resolution(case: dict) -> dict:
    """What policy says the outcome should be, given the evidence in the case."""
    po_price = {ln["sku"]: ln["unit_price"] for ln in case["po"]["lines"]}
    received = {ln["sku"]: ln["qty"] for ln in case["receipt"]["lines"]}
    contract = case.get("contract_prices", {})
    amount, po_updates, unexplained, short = 0.0, [], False, False
    for line in case["invoice"]["lines"]:
        sku = line["sku"]
        price = po_price.get(sku)
        if price is None:
            unexplained = True
            continue
        if abs(line["unit_price"] - price) > 0.005:
            c = contract.get(sku)
            if c and abs(c["unit_price"] - line["unit_price"]) < 0.005:
                price = line["unit_price"]
                po_updates.append({"sku": sku, "unit_price": price, "clause": c["clause"]})
            else:
                unexplained = True
        qty = min(line["qty"], received.get(sku, 0))
        short |= qty < line["qty"]
        amount += qty * price
    if unexplained:
        action = "escalate"
    elif short:
        action = "short_pay"
    elif po_updates:
        action = "approve_with_po_update"
    else:
        action = "approve"
    return {"action": action, "approved_amount": round(amount, 2), "po_price_updates": po_updates}


def verify_proposal(case: dict, proposal: dict) -> list[str]:
    """Independent checker for the LLM's proposal. Returns a list of problems (empty = pass)."""
    problems = []
    exp = expected_resolution(case)
    if proposal.get("action") not in {"approve", "approve_with_po_update", "short_pay", "escalate"}:
        problems.append(f"unknown action {proposal.get('action')!r}")
    elif proposal["action"] != exp["action"]:
        problems.append(f"action should be {exp['action']}, got {proposal['action']}")
    try:
        amt = float(proposal.get("approved_amount"))
    except (TypeError, ValueError):
        amt = None
    if amt is None or abs(amt - exp["approved_amount"]) > 0.01:
        problems.append(f"approved_amount should be {exp['approved_amount']:.2f} (min of invoiced and received qty x allowed price), got {proposal.get('approved_amount')}")
    if len(str(proposal.get("rationale", "")).strip()) < 20:
        problems.append("rationale missing: explain the discrepancy and cite evidence")
    if exp["action"] == "approve_with_po_update" and "clause" not in str(proposal.get("rationale", "")).lower() \
            and "contract" not in str(proposal.get("rationale", "")).lower():
        problems.append("rationale must cite the contract clause that justifies the new price")
    return problems
