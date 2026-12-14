"""The orchestration graph (LangGraph).

fetch ─► (duplicate? ─► reject) (no PO? ─► escalate) ─► match ─┬─ clean ─────────────────► autonomy
                                                               └─ exceptions ─► investigate ⇄ verify ─► autonomy
autonomy ─► Level 4: post automatically        (clean match and amount <= limit)
         └► Level 3: approval (interrupt; waits for a human) ─► post | reject

* investigate is the only LLM step. verify is plain code (loop engineering: an independent checker).
* All tool calls go through the harness ToolGateway (allowlist, budget, audit).
* State is checkpointed after every node, so a run can pause for days and resume.
"""
from __future__ import annotations

import json
import operator
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .harness import BudgetExceeded, ToolGateway
from .llm import parse_json
from .matching import line_total, three_way_match, verify_proposal
from .prompts import SYSTEM_PROMPT, investigation_prompt


class InvoiceState(TypedDict, total=False):
    invoice_id: str
    invoice: dict
    po: dict
    receipt: dict
    duplicates: dict
    discrepancies: list[dict]
    contract_prices: dict
    proposal: dict
    attempts: int
    feedback: list[str]
    autonomy_level: int
    decision: dict
    status: str
    result: dict
    trace: Annotated[list[str], operator.add]


def build_graph(gateway: ToolGateway, llm, checkpointer=None):
    cfg = gateway.config
    limit = cfg["autonomy"]["auto_post_limit"]
    max_attempts = cfg["budgets"]["max_attempts"]

    async def fetch(s: InvoiceState) -> dict:
        rid = s["invoice_id"]
        inv = await gateway.call(rid, "get_invoice", invoice_id=rid)
        out: dict[str, Any] = {"invoice": inv, "trace": [f"fetch: invoice found={inv.get('found')}"]}
        if inv.get("found") and inv.get("po_id"):
            out["po"] = await gateway.call(rid, "get_purchase_order", po_id=inv["po_id"])
            out["receipt"] = await gateway.call(rid, "get_goods_receipt", po_id=inv["po_id"])
        out["duplicates"] = await gateway.call(rid, "find_duplicates", invoice_id=rid)
        return out

    def after_fetch(s: InvoiceState) -> str:
        if not s["invoice"].get("found") or not s["invoice"].get("po_id") or not s.get("po", {}).get("found"):
            return "escalate"
        if s["duplicates"].get("already_posted"):
            return "reject_duplicate"
        return "match"

    async def match(s: InvoiceState) -> dict:
        issues = three_way_match(s["invoice"], s["po"], s["receipt"])
        return {"discrepancies": issues, "attempts": 0, "feedback": [],
                "trace": [f"match: {len(issues)} discrepancy(ies) {[i['type'] for i in issues]}"]}

    async def investigate(s: InvoiceState) -> dict:
        rid, inv = s["invoice_id"], s["invoice"]
        prices = dict(s.get("contract_prices") or {})
        for d in s["discrepancies"]:
            if d["type"] == "price" and d["sku"] not in prices:
                c = await gateway.call(rid, "get_contract_price", vendor_id=inv["vendor_id"], sku=d["sku"], on_date=inv["date"])
                if c.get("found"):
                    prices[d["sku"]] = c
        attempt = s.get("attempts", 0) + 1
        case = {"invoice": {k: inv[k] for k in ("vendor_id", "date", "lines")}, "po": {"lines": s["po"]["lines"]},
                "receipt": {"lines": s["receipt"]["lines"]}, "discrepancies": s["discrepancies"], "contract_prices": prices}
        raw = llm.complete(SYSTEM_PROMPT, investigation_prompt(json.dumps(case, indent=1), attempt, s.get("feedback", [])))
        proposal = parse_json(raw)
        return {"contract_prices": prices, "proposal": proposal, "attempts": attempt,
                "trace": [f"investigate#{attempt}: {proposal.get('action')} {proposal.get('approved_amount')}"]}

    async def verify(s: InvoiceState) -> dict:
        case = {"invoice": s["invoice"], "po": s["po"], "receipt": s["receipt"], "contract_prices": s.get("contract_prices", {})}
        problems = verify_proposal(case, s["proposal"])
        return {"feedback": problems, "trace": [f"verify: {'PASS' if not problems else 'FAIL ' + '; '.join(problems)}"]}

    def after_verify(s: InvoiceState) -> str:
        if not s["feedback"]:
            return "escalate" if s["proposal"]["action"] == "escalate" else "autonomy"
        return "investigate" if s["attempts"] < max_attempts else "escalate"

    async def autonomy(s: InvoiceState) -> dict:
        clean = not s.get("discrepancies")
        amount = line_total(s["invoice"]["lines"]) if clean else float(s["proposal"]["approved_amount"])
        level = 4 if clean and amount <= limit else 3
        return {"autonomy_level": level, "result": {"amount": amount},
                "trace": [f"autonomy: level {level} ({'auto-post' if level == 4 else 'needs human approval'}) amount {amount:.2f}"]}

    def after_autonomy(s: InvoiceState) -> str:
        return "post" if s["autonomy_level"] == 4 else "approval"

    async def approval(s: InvoiceState) -> dict:
        # Pauses the graph. The checkpoint is saved; resume later with Command(resume={...}).
        decision = interrupt({
            "invoice_id": s["invoice_id"], "amount": s["result"]["amount"],
            "proposal": s.get("proposal"), "discrepancies": s.get("discrepancies"),
            "question": "Approve posting this invoice?",
        })
        return {"decision": decision, "trace": [f"approval: {decision.get('decision')} by {decision.get('by')}"]}

    def after_approval(s: InvoiceState) -> str:
        return "post" if s["decision"].get("decision") == "approve" else "reject"

    async def post(s: InvoiceState) -> dict:
        rid = s["invoice_id"]
        args: dict[str, Any] = {"invoice_id": rid, "amount": s["result"]["amount"]}
        if s.get("decision", {}).get("decision") == "approve":
            args["approval_ref"] = f"APR-{rid}-{s['decision'].get('by', 'unknown')}"
        updates = (s.get("proposal") or {}).get("po_price_updates") or []
        if updates:
            args["po_price_updates"] = [{"sku": u["sku"], "unit_price": u["unit_price"]} for u in updates]
        res = await gateway.call(rid, "post_invoice", **args)
        status = "posted" if res.get("ok") else "post_failed"
        return {"status": status, "result": {**s["result"], **res}, "trace": [f"post: {status} {res.get('doc_no', res.get('error', ''))}"]}

    async def reject(s: InvoiceState) -> dict:
        t = await gateway.call(s["invoice_id"], "create_ticket", invoice_id=s["invoice_id"],
                               reason=f"Rejected by {s['decision'].get('by')}: {s['decision'].get('comment', 'no comment')}")
        return {"status": "rejected", "result": {**s.get("result", {}), "ticket": t}, "trace": ["reject: ticket " + t.get("ticket_id", "")]}

    async def reject_duplicate(s: InvoiceState) -> dict:
        return {"status": "rejected_duplicate", "result": {"duplicate_of": s["duplicates"]["already_posted"]},
                "trace": [f"duplicate of {s['duplicates']['already_posted']}: not paid"]}

    async def escalate(s: InvoiceState) -> dict:
        reason = "missing invoice or purchase order" if not s.get("po", {}).get("found") else \
            f"could not resolve automatically: {s.get('proposal', {}).get('rationale') or '; '.join(s.get('feedback', []))}"
        t = await gateway.call(s["invoice_id"], "create_ticket", invoice_id=s["invoice_id"], reason=reason)
        return {"status": "escalated", "result": {"ticket": t, "reason": reason}, "trace": [f"escalate: {t.get('ticket_id')} {reason}"]}

    g = StateGraph(InvoiceState)
    for name, fn in [("fetch", fetch), ("match", match), ("investigate", investigate), ("verify", verify),
                     ("autonomy", autonomy), ("approval", approval), ("post", post), ("reject", reject),
                     ("reject_duplicate", reject_duplicate), ("escalate", escalate)]:
        g.add_node(name, fn)
    g.add_edge(START, "fetch")
    g.add_conditional_edges("fetch", after_fetch, ["match", "escalate", "reject_duplicate"])
    g.add_conditional_edges("match", lambda s: "investigate" if s["discrepancies"] else "autonomy", ["investigate", "autonomy"])
    g.add_edge("investigate", "verify")
    g.add_conditional_edges("verify", after_verify, ["investigate", "autonomy", "escalate"])
    g.add_conditional_edges("autonomy", after_autonomy, ["post", "approval"])
    g.add_conditional_edges("approval", after_approval, ["post", "reject"])
    for end in ("post", "reject", "reject_duplicate", "escalate"):
        g.add_edge(end, END)
    return g.compile(checkpointer=checkpointer)


async def run_invoice(graph, invoice_id: str) -> dict:
    """Start (or continue) a run. Returns final state, or the pending interrupt payload."""
    config = {"configurable": {"thread_id": invoice_id}}
    try:
        state = await graph.ainvoke({"invoice_id": invoice_id, "trace": []}, config)
    except BudgetExceeded as e:
        return {"invoice_id": invoice_id, "status": "stopped_budget", "trace": [str(e)]}
    return _summarize(graph, state, config)


async def resume_invoice(graph, invoice_id: str, decision: dict) -> dict:
    from langgraph.types import Command
    config = {"configurable": {"thread_id": invoice_id}}
    state = await graph.ainvoke(Command(resume=decision), config)
    return _summarize(graph, state, config)


def _summarize(graph, state: dict, config: dict) -> dict:
    if "__interrupt__" in state:
        payload = state["__interrupt__"][0].value
        return {"invoice_id": payload["invoice_id"], "status": "awaiting_approval", "approval_request": payload,
                "trace": state.get("trace", [])}
    return {"invoice_id": state["invoice_id"], "status": state.get("status"), "result": state.get("result"),
            "autonomy_level": state.get("autonomy_level"), "trace": state.get("trace", [])}
