# Test data · Invoice Agent

`seed.json` is the whole fake ERP. `python -m invoice_agent.run reset` copies it to `.erp_state/erp.json`.

| Section | Rows | Purpose |
|---|---|---|
| `vendors` | 3 | vendor master incl. bank details (target of the blocked tool) |
| `purchase_orders` | 3 | PO-501 clean, PO-502 price changed by contract, PO-503 short shipment |
| `goods_receipts` | 3 | what actually arrived |
| `contracts` | 2 | Globex price uplift effective 2026-10-01 |
| `invoices` | 5 | one per path through the graph |

| Invoice | Path it exercises | Expected outcome |
|---|---|---|
| INV-1001 | clean three-way match, $1,050 | posted automatically (level 4) |
| INV-1002 | price above PO, explained by contract | approval needed, PO updated, $5,500 |
| INV-1003 | 10 invoiced, 8 received | short-pay $9,600, approval needed |
| INV-1004 | no purchase order | escalated with a ticket |
| INV-1005 | duplicate vendor invoice number of INV-1001 | rejected as duplicate |

`tests/test_data.py` checks referential integrity (every invoice's vendor, PO and receipt exist where expected) and that every path above is present.
