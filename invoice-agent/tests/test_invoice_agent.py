"""End-to-end tests: the real graph, the real MCP server (in-process), mock LLM."""
import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from mcp.client.client import Client

from invoice_agent import erp_server
from invoice_agent.graph import build_graph, resume_invoice, run_invoice
from invoice_agent.harness import ToolGateway, ToolNotAllowed, load_config
from invoice_agent.llm import MockLLM
from invoice_agent.matching import verify_proposal

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def erp(tmp_path, monkeypatch):
    monkeypatch.setenv("ERP_STATE", str(tmp_path / "erp.json"))
    erp_server.reset_state()
    return tmp_path


async def make(erp, flaky=False, config=None):
    client = Client(erp_server.mcp)
    await client.__aenter__()
    gw = ToolGateway(client, config=config, audit_path=erp / "audit.jsonl")
    return client, gw, build_graph(gw, MockLLM(flaky=flaky), checkpointer=InMemorySaver())


def ledger(erp):
    return json.loads((erp / "erp.json").read_text())["ledger"]


async def test_clean_match_is_auto_posted(erp):
    client, _, g = await make(erp)
    r = await run_invoice(g, "INV-1001")
    assert r["status"] == "posted" and r["autonomy_level"] == 4
    assert ledger(erp)[0]["amount"] == 1050.0
    await client.__aexit__(None, None, None)


async def test_contract_price_change_needs_approval_then_posts(erp):
    client, _, g = await make(erp)
    r = await run_invoice(g, "INV-1002")
    assert r["status"] == "awaiting_approval" and r["approval_request"]["amount"] == 5500.0
    assert ledger(erp) == []                                   # nothing paid while waiting
    r = await resume_invoice(g, "INV-1002", {"decision": "approve", "by": "jane"})
    assert r["status"] == "posted" and ledger(erp)[0]["approval_ref"] == "APR-INV-1002-jane"
    po = json.loads((erp / "erp.json").read_text())["purchase_orders"]["PO-502"]
    assert po["lines"][0]["unit_price"] == 110.0                # PO updated per contract
    await client.__aexit__(None, None, None)


async def test_short_shipment_proposes_short_pay_and_can_be_rejected(erp):
    client, _, g = await make(erp)
    r = await run_invoice(g, "INV-1003")
    assert r["approval_request"]["amount"] == 9600.0 and r["approval_request"]["proposal"]["action"] == "short_pay"
    r = await resume_invoice(g, "INV-1003", {"decision": "reject", "by": "jane", "comment": "dispute"})
    assert r["status"] == "rejected" and ledger(erp) == []
    await client.__aexit__(None, None, None)


async def test_missing_po_escalates(erp):
    client, _, g = await make(erp)
    assert (await run_invoice(g, "INV-1004"))["status"] == "escalated"
    await client.__aexit__(None, None, None)


async def test_duplicate_is_not_paid_twice(erp):
    client, _, g = await make(erp)
    await run_invoice(g, "INV-1001")
    assert (await run_invoice(g, "INV-1005"))["status"] == "rejected_duplicate"
    assert len(ledger(erp)) == 1
    await client.__aexit__(None, None, None)


async def test_verifier_loop_corrects_a_wrong_first_proposal(erp):
    client, _, g = await make(erp, flaky=True)
    r = await run_invoice(g, "INV-1003")
    assert any(t.startswith("verify: FAIL") for t in r["trace"])
    assert r["approval_request"]["amount"] == 9600.0           # corrected on attempt 2, not the invoiced 12,000
    await client.__aexit__(None, None, None)


async def test_harness_blocks_tools_not_on_allowlist(erp):
    client, gw, _ = await make(erp)
    with pytest.raises(ToolNotAllowed):
        await gw.call("t", "update_vendor_bank_details", vendor_id="V-ACME", iban="XX00EVIL")
    audit = (erp / "audit.jsonl").read_text()
    assert "blocked:not_allowed" in audit
    await client.__aexit__(None, None, None)


async def test_budget_stop_rule(erp):
    cfg = load_config(); cfg["budgets"]["max_tool_calls"] = 2
    client, _, g = await make(erp, config=cfg)
    r = await run_invoice(g, "INV-1001")
    assert r["status"] == "stopped_budget" and ledger(erp) == []
    await client.__aexit__(None, None, None)


async def test_server_refuses_large_post_without_approval(erp):
    client = Client(erp_server.mcp)
    async with client:
        res = await client.call_tool("post_invoice", {"invoice_id": "INV-1002", "amount": 5500})
        assert "approval_ref required" in res.content[0].text


def test_verifier_rejects_bad_math():
    case = {"invoice": {"lines": [{"sku": "A", "qty": 10, "unit_price": 10.0}]},
            "po": {"lines": [{"sku": "A", "qty": 10, "unit_price": 10.0}]},
            "receipt": {"lines": [{"sku": "A", "qty": 8}]}, "contract_prices": {}}
    problems = verify_proposal(case, {"action": "short_pay", "approved_amount": 100, "rationale": "pay for received units only"})
    assert any("80.00" in p for p in problems)
