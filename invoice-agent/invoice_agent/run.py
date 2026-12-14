"""CLI for the invoice agent.

    python -m invoice_agent.run reset                      # restore ERP seed data, clear checkpoints
    python -m invoice_agent.run process INV-1001 INV-1002  # run invoices (pauses ones that need approval)
    python -m invoice_agent.run pending                    # list runs waiting for a human
    python -m invoice_agent.run approve INV-1002 --by jane # resume a paused run
    python -m invoice_agent.run reject  INV-1003 --by jane --comment "dispute with vendor"
    python -m invoice_agent.run ledger                     # what was actually posted
    python -m invoice_agent.run blocked-demo               # try a tool the harness forbids

The ERP runs as a separate MCP server process (stdio). Checkpoints live in .erp_state/checkpoints.db,
so you can stop the program after `process` and approve hours later.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from mcp.client.client import Client
from mcp.client.stdio import StdioServerParameters

from .graph import build_graph, resume_invoice, run_invoice
from .harness import ROOT, ToolGateway, ToolNotAllowed
from .llm import get_llm

STATE_DIR = ROOT / ".erp_state"
SERVER = ROOT / "invoice_agent" / "erp_server.py"


def server_params() -> StdioServerParameters:
    env = dict(os.environ, ERP_STATE=str(STATE_DIR / "erp.json"))
    return StdioServerParameters(command=sys.executable, args=[str(SERVER)], env=env)


def show(r: dict) -> None:
    print(f"\n== {r['invoice_id']}: {r['status'].upper()}" + (f" (autonomy level {r['autonomy_level']})" if r.get("autonomy_level") else ""))
    for t in r.get("trace", []):
        print("   ·", t)
    if r["status"] == "awaiting_approval":
        req = r["approval_request"]
        print(f"   → needs approval: amount {req['amount']:.2f}; proposal: {req['proposal'] and req['proposal'].get('rationale')}")


async def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="invoice_agent")
    ap.add_argument("cmd", choices=["reset", "process", "pending", "approve", "reject", "ledger", "blocked-demo"])
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--by", default="ap.lead")
    ap.add_argument("--comment", default="")
    a = ap.parse_args(argv)

    if a.cmd == "reset":
        shutil.rmtree(STATE_DIR, ignore_errors=True)
        STATE_DIR.mkdir(parents=True)
        shutil.copy(ROOT / "data" / "seed.json", STATE_DIR / "erp.json")
        print("ERP state reset; checkpoints and audit log cleared.")
        return 0
    STATE_DIR.mkdir(exist_ok=True)
    if not (STATE_DIR / "erp.json").exists():
        shutil.copy(ROOT / "data" / "seed.json", STATE_DIR / "erp.json")
    if a.cmd == "ledger":
        data = json.loads((STATE_DIR / "erp.json").read_text())
        print(json.dumps({"ledger": data["ledger"], "tickets": data["tickets"]}, indent=2))
        return 0

    llm = get_llm()
    async with Client(server_params()) as client, AsyncSqliteSaver.from_conn_string(str(STATE_DIR / "checkpoints.db")) as saver:
        gateway = ToolGateway(client)
        graph = build_graph(gateway, llm, checkpointer=saver)
        if a.cmd == "process":
            print(f"model: {llm.name}")
            for inv in a.ids or ["INV-1001", "INV-1002", "INV-1003", "INV-1004", "INV-1005"]:
                show(await run_invoice(graph, inv))
        elif a.cmd == "pending":
            seen: list[str] = []
            async for cp in saver.alist(None):  # collect first; don't query while iterating the cursor
                tid = cp.config["configurable"]["thread_id"]
                if tid not in seen:
                    seen.append(tid)
            waiting = 0
            for tid in sorted(seen):
                st = await graph.aget_state({"configurable": {"thread_id": tid}})
                if st.next and "approval" in st.next:
                    waiting += 1
                    print(f"{tid}: waiting for approval (amount {st.values['result']['amount']:.2f})")
            if not waiting:
                print("nothing waiting for approval")
        elif a.cmd in ("approve", "reject"):
            for inv in a.ids:
                show(await resume_invoice(graph, inv, {"decision": a.cmd, "by": a.by, "comment": a.comment}))
        elif a.cmd == "blocked-demo":
            try:
                await gateway.call("demo", "update_vendor_bank_details", vendor_id="V-ACME", iban="XX00EVIL")
            except ToolNotAllowed as e:
                print(f"Harness blocked the call: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
