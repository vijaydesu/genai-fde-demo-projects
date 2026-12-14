import pytest

from memctl.evidence import (
    EvidenceStore,
    Insight,
    checks,
    descend,
    evaluate,
    fill,
    load_insights,
    load_ops_tasks,
    load_runs,
    run_task,
)

TASKS = {t.id: t for t in load_ops_tasks()}


@pytest.fixture
def store() -> EvidenceStore:
    return EvidenceStore(load_runs(), load_insights())


def test_writer_rejects_insights_without_real_evidence(store):
    with pytest.raises(ValueError):
        Insight(id="x", template="restart-ledger", run="r01", spans=[], text="t", tool="restart_now")  # no links at all
    with pytest.raises(ValueError, match="not in run"):
        store.add_insight(Insight(id="x", template="restart-ledger", run="r01", spans=["r03.s1"], text="t", tool="restart_now"))
    with pytest.raises(ValueError, match="unknown run"):
        store.add_insight(Insight(id="y", template="restart-ledger", run="r99", spans=["r99.s1"], text="t", tool="restart_now"))


def test_each_check_fires_on_its_case(store):
    assert not any(checks(store.retrieve(TASKS["o01"]), store).values())
    assert checks(store.retrieve(TASKS["o06"]), store)["failed_origin"] == ["i06"]
    fired = checks(store.retrieve(TASKS["o08"]), store)
    assert sorted(fired["conflict"]) == ["i08a", "i08b"] and fired["failed_origin"] == ["i08b"]
    assert checks(store.retrieve(TASKS["o10"]), store)["missing_detail"] == ["i10"]


def test_descent_reads_compilations_and_spans(store):
    ev = descend(store.retrieve(TASKS["o08"]), store)
    assert ev.passed[0].args["target"] == "orders-replica-2" and ev.failed[0].args["target"] == "orders-replica-1"
    assert any("lag 2,400 s" in t for t in ev.text)
    # a vague insight's missing argument is guessed from the default, which is why insights alone fail here
    i10 = next(i for i in load_insights() if i.id == "i10")
    assert fill(i10.advice, TASKS["o10"].default).args["size_gb"] == "500"


def test_trace_linked_avoids_a_lesson_from_a_failed_run(store):
    bad = run_task("insights-only", TASKS["o06"], store)
    good = run_task("trace-linked", TASKS["o06"], store)
    assert not bad.success and bad.action.args["to"] == "v41"
    assert good.success and good.descended == ["i06"] and good.used == []
    assert good.input_tokens > bad.input_tokens  # reading the evidence costs tokens


def test_gain_and_regression_are_reported_separately():
    p = evaluate()["policies"]
    assert p["insights-only"]["regression_tasks"] == ["o06", "o07"]
    assert p["trace-linked"]["regression_tasks"] == [] and p["trace-linked"]["gain_tasks"] == ["o01", "o02", "o03", "o08", "o09", "o10", "o11"]
    assert p["trace-linked"]["success_rate"] > p["insights-only"]["success_rate"] > p["no-memory"]["success_rate"]
    assert p["trace-linked"]["used_insights_linked"]
