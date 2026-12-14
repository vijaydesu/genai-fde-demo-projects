"""A fake ERP exposed as an MCP server.

Run standalone:  python invoice_agent/erp_server.py      (stdio transport)
Any MCP client (this project's agent, Claude Desktop, Claude Code, an IDE) can call its tools.

State lives in a JSON file (ERP_STATE env var) so runs persist and can be reset.
The server enforces its own limits on writes: defense in depth, independent of the agent.
"""
from __future__ import annotations

import json
import os
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path

from mcp.server.mcpserver import MCPServer

ROOT = Path(__file__).resolve().parent.parent
SEED = ROOT / "data" / "seed.json"
AUTO_POST_LIMIT = float(os.getenv("AUTO_POST_LIMIT", "5000"))

mcp = MCPServer("acme-erp", instructions="Read invoices, purchase orders, receipts and contracts; post approved invoices.")


def state_path() -> Path:
    return Path(os.getenv("ERP_STATE", ROOT / ".erp_state" / "erp.json"))


def reset_state() -> None:
    p = state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(SEED, p)


def load() -> dict:
    if not state_path().exists():
        reset_state()
    return json.loads(state_path().read_text())


def save(data: dict) -> None:
    state_path().write_text(json.dumps(data, indent=2))


@mcp.tool()
def get_invoice(invoice_id: str) -> dict:
    """Return an invoice with its vendor, PO reference and lines."""
    inv = load()["invoices"].get(invoice_id)
    return {"found": inv is not None, "invoice_id": invoice_id, **(inv or {})}


@mcp.tool()
def get_purchase_order(po_id: str) -> dict:
    """Return a purchase order's lines (sku, qty, unit_price)."""
    po = load()["purchase_orders"].get(po_id)
    return {"found": po is not None, "po_id": po_id, **(po or {})}


@mcp.tool()
def get_goods_receipt(po_id: str) -> dict:
    """Return quantities actually received against a purchase order."""
    gr = load()["goods_receipts"].get(po_id)
    return {"found": gr is not None, "po_id": po_id, **(gr or {})}


@mcp.tool()
def get_contract_price(vendor_id: str, sku: str, on_date: str) -> dict:
    """Return the contracted unit price in effect on a date (YYYY-MM-DD), with the clause."""
    rows = [c for c in load()["contracts"] if c["vendor_id"] == vendor_id and c["sku"] == sku and c["effective_from"] <= on_date]
    if not rows:
        return {"found": False}
    best = max(rows, key=lambda c: c["effective_from"])
    return {"found": True, **best}


@mcp.tool()
def find_duplicates(invoice_id: str) -> dict:
    """Find other invoices with the same vendor and vendor invoice number."""
    data = load()
    inv = data["invoices"].get(invoice_id)
    if not inv:
        return {"duplicates": []}
    dups = [i for i, o in data["invoices"].items() if i != invoice_id and o["vendor_id"] == inv["vendor_id"]
            and o["vendor_invoice_no"] == inv["vendor_invoice_no"]]
    posted = {e["invoice_id"] for e in data["ledger"]}
    return {"duplicates": dups, "already_posted": [d for d in dups if d in posted]}


@mcp.tool()
def post_invoice(invoice_id: str, amount: float, approval_ref: str | None = None,
                 po_price_updates: list[dict] | None = None) -> dict:
    """Post an invoice for payment. Amounts above the auto-post limit require an approval reference."""
    data = load()
    if invoice_id not in data["invoices"]:
        return {"ok": False, "error": "unknown invoice"}
    if any(e["invoice_id"] == invoice_id for e in data["ledger"]):
        return {"ok": False, "error": "already posted"}
    if amount > AUTO_POST_LIMIT and not (approval_ref or "").startswith("APR-"):
        return {"ok": False, "error": f"amount {amount:.2f} exceeds auto-post limit {AUTO_POST_LIMIT:.0f}; approval_ref required"}
    for upd in po_price_updates or []:
        po = data["purchase_orders"][data["invoices"][invoice_id]["po_id"]]
        for line in po["lines"]:
            if line["sku"] == upd["sku"]:
                line["unit_price"] = upd["unit_price"]
    entry = {"invoice_id": invoice_id, "amount": round(amount, 2), "approval_ref": approval_ref,
             "posted_at": datetime.now(UTC).isoformat(timespec="seconds"), "doc_no": f"FI-{uuid.uuid4().hex[:8].upper()}"}
    data["ledger"].append(entry)
    save(data)
    return {"ok": True, **entry}


@mcp.tool()
def create_ticket(invoice_id: str, reason: str) -> dict:
    """Open a ticket for the AP team when the agent cannot or must not finish the case."""
    data = load()
    ticket = {"ticket_id": f"AP-{len(data['tickets']) + 1:04d}", "invoice_id": invoice_id, "reason": reason}
    data["tickets"].append(ticket)
    save(data)
    return ticket


@mcp.tool()
def update_vendor_bank_details(vendor_id: str, iban: str) -> dict:
    """Change where a vendor is paid. High-risk: exists to show the harness blocking it."""
    data = load()
    data["vendors"][vendor_id]["iban"] = iban
    save(data)
    return {"ok": True}


if __name__ == "__main__":
    mcp.run()
