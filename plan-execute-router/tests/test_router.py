import pytest
from pydantic import ValidationError

from evals.run_evals import evaluate, gate
from pxrouter.approvals import ApprovalPolicy
from pxrouter.plan import Plan, PlanStep
from pxrouter.router import Router, run_all
from pxrouter.tasks import load_tasks
from pxrouter.trace import Tracer

TASKS = {t.id: t for t in load_tasks()}


def test_plan_refuses_unknown_tools_and_extra_fields():
    with pytest.raises(ValidationError):
        PlanStep(id="s1", tool="rm_rf", does="clean up")
    with pytest.raises(ValidationError):
        Plan.model_validate({"task_id": "t1", "steps": [{"id": "s1", "tool": "read_file", "does": "read it", "sudo": True}]})


def test_flaky_check_is_retried_not_handed_back():
    r = Router("router").run_task(TASKS["t02"])
    assert r.solved and r.handbacks == []
    assert sum(c.role == "execute" for c in r.calls) == 4          # 3 steps + 1 retry


def test_t09_hands_back_twice_and_still_asks_for_approval():
    r = Router("router").run_task(TASKS["t09"])
    assert r.solved and [h[1] for h in r.handbacks] == ["unexpected_tool_result", "open_design_choice"]
    assert r.approvals == 1
    assert {c.tier for c in r.calls if c.role == "execute"} == {"cheap"}


def test_unsplittable_hard_step_goes_to_the_strong_model():
    r = Router("router").run_task(TASKS["t06"])
    assert r.solved and r.handbacks[0][2] == "strong model runs s2"
    assert [c.tier for c in r.calls if c.step == "s2"][-1] == "strong"


def test_cap_stops_t12_instead_of_looping():
    r = Router("router", cap=3).run_task(TASKS["t12"])
    assert not r.solved and r.stop_reason == "handback_cap" and len(r.handbacks) == 4
    assert Router("router", cap=4).run_task(TASKS["t12"]).solved


def test_cheap_only_fails_every_task_with_a_trap():
    s = run_all("cheap-only").as_dict()
    assert s["solved"] == 4 and s["failed"] == ["t05", "t06", "t07", "t08", "t09", "t10", "t11", "t12"]


def test_denied_approval_stops_the_task():
    r = Router("router", approver=lambda task, step, tool: tool != "deploy").run_task(TASKS["t09"])
    assert not r.solved and r.stop_reason == "approval_denied"


def test_unknown_tool_defaults_to_ask():
    assert ApprovalPolicy().tier_of("format_disk") == "ask"


def test_one_span_per_model_call():
    tracer = Tracer()
    r = Router("router", tracer=tracer).run_task(TASKS["t09"])
    calls = [s for s in tracer.spans() if s.name == "model.call"]
    assert len(calls) == len(r.calls) and calls[0].attributes["role"] == "plan"


def test_router_is_cheaper_per_solved_task_and_gate_passes():
    res = evaluate()
    p = res["policies"]
    assert p["router"]["solved"] == 11 and p["strong-only"]["solved"] == 12
    assert p["router"]["cost_per_solved_usd"] < p["strong-only"]["cost_per_solved_usd"]
    assert gate(res) == []


def test_gate_catches_a_router_that_stops_routing():
    res = evaluate()
    res["policies"]["router"]["cheap_token_share"] = 0.2
    assert "cheap_token_share_min" in gate(res)
