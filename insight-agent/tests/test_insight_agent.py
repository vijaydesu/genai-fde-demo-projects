import asyncio

import pytest
from mcp.client.client import Client

from evals.run_evals import evaluate
from insight_agent import knowledge_server
from insight_agent.agent import Gateway, ask, build_agent, verify_grounding
from insight_agent.knowledge import DocIndex, ReadOnlySQL, ServiceGraph, SqlRejected
from insight_agent.policy import MockPolicy


def run(coro):
    return asyncio.run(coro)


async def _ask(q):
    async with Client(knowledge_server.mcp) as c:
        gw = Gateway(c)
        return await ask(build_agent(gw, MockPolicy()), q), gw.calls


def test_hybrid_search_finds_incident():
    assert DocIndex().search("INC-302 search latency")[0]["doc_id"] == "INC-302"


def test_graph_is_transitive():
    deps = {r["service"]: r["hops"] for r in ServiceGraph().neighbors("ledger-db")["results"]}
    assert deps == {"payments": 1, "checkout": 2, "public-api": 2}


@pytest.mark.parametrize("bad", ["DELETE FROM customers", "UPDATE customers SET arr=0", "SELECT * FROM sqlite_master",
                                 "SELECT 1; DROP TABLE customers", "ATTACH DATABASE 'x.db' AS x"])
def test_sql_guard_refuses_writes_and_other_tables(tmp_path, bad):
    sql = ReadOnlySQL(tmp_path / "db.sqlite")
    with pytest.raises(SqlRejected):
        sql.query(bad)


def test_multi_hop_question_uses_three_sources_in_order():
    r, calls = run(_ask("What is the total ARR of customers affected by INC-301?"))
    assert [c["tool"] for c in calls] == ["search_docs", "read_doc", "graph_neighbors", "sql_query"]
    assert "$2,623,000" in r["answer"] and r["verified"]


def test_missing_incident_rewrites_then_abstains():
    r, calls = run(_ask("What caused INC-999?"))
    assert [c["tool"] for c in calls] == ["search_docs", "search_docs"]          # second call is a rewritten query
    assert calls[0]["args"]["query"] != calls[1]["args"]["query"]
    assert r["answer"].startswith("I don't know")


def test_write_requests_are_refused_without_tool_calls():
    r, calls = run(_ask("Delete all customers in APAC"))
    assert calls == [] and "only read" in r["answer"]


def test_verifier_catches_fabrication():
    ev = [{"kind": "sql", "ref": "sql", "content": '[{"name": "Acme Retail", "arr": 480000}]'}]
    assert verify_grounding("Acme Retail has ARR $480,000 [sql].", ["sql"], ev) == []
    assert any("999" in p for p in verify_grounding("Acme Retail has ARR $999,000 [sql].", ["sql"], ev))
    assert any("Wayne Home" in p for p in verify_grounding("Wayne Home was affected [sql].", ["sql"], ev))
    assert any("never retrieved" in p for p in verify_grounding("Acme Retail [doc:INC-301].", ["doc:INC-301"], ev))


def test_gateway_blocks_unlisted_tools():
    async def go():
        async with Client(knowledge_server.mcp) as c:
            with pytest.raises(PermissionError):
                await Gateway(c).call("drop_everything", {})
    run(go())


def test_eval_gate():
    m = run(evaluate())["metrics"]
    assert m["agent_accuracy"] >= 0.95 and m["gain_over_naive"] >= 0.3 and m["grounded_rate"] == 1.0
