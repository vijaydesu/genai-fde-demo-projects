import json
from pathlib import Path

from concierge.cascade import CarefulDecider, Cascade, calibration, run, sweep
from concierge.decisions import ROUTES, MockDecider
from evals.run_evals import evaluate, evaluate_cascade

ROOT = Path(__file__).resolve().parent.parent
LABELS = [json.loads(x) for x in (ROOT / "data" / "routing_labels.jsonl").read_text().splitlines() if x.strip()]
SMALL, LARGE = MockDecider([], []), CarefulDecider([], [])


def test_confident_small_answers_are_not_escalated():
    c = Cascade(SMALL, LARGE, threshold=0.8)
    d = c.choose("Show me waterproof hiking boots under $150", ROUTES)
    assert d.value == "product_search" and c.stats.small == 1 and c.stats.escalated == 0


def test_unsure_answers_escalate_and_the_larger_model_fixes_them():
    c = Cascade(SMALL, LARGE, threshold=0.8)
    assert SMALL.choose("Is my refund for A-5002 on its way?", ROUTES).value == "start_return"
    d = c.choose("Is my refund for A-5002 on its way?", ROUTES)
    assert d.value == "order_status" and c.stats.escalated == 1


def test_out_of_scope_goes_to_a_person():
    c = Cascade(SMALL, LARGE, threshold=0.8)
    assert c.choose("What's your CEO's salary?", ROUTES).value == "unclear"
    assert c.stats.to_human == 1


def test_cascade_beats_small_and_costs_less_than_large():
    rows = {r["policy"]: r for r in sweep(SMALL, LARGE, LABELS, ROUTES, [0.8], 0.00002, 0.002)}
    assert rows["cascade@0.8"]["accuracy"] > rows["small-only"]["accuracy"]
    assert rows["cascade@0.8"]["cost"] < rows["large-only"]["cost"]


def test_a_confidently_wrong_answer_is_never_escalated():
    """The cascade trusts confidence, so a confident mistake slips through; calibration counts these."""
    res = {r["id"]: r for r in run(Cascade(SMALL, LARGE, 0.9), LABELS, ROUTES)}
    assert not res["r17"]["correct"] and res["r17"]["confidence"] >= 0.9
    assert calibration([(r["confidence"], r["correct"]) for r in run(SMALL, LABELS, ROUTES)])["confident_wrong"] == 1


def test_sharpening_confidence_does_not_fix_calibration():
    """Lower softmax temperature makes the small model sound surer, and makes more of its mistakes confident."""
    def confident_wrong(t):
        pairs = []
        for row in LABELS:
            d = SMALL.choose(row["text"], ROUTES, t)
            pairs.append((d.confidence, d.value == row["route"]))
        return calibration(pairs)["confident_wrong"]
    assert confident_wrong(0.2) > confident_wrong(0.6)


def test_supervisor_runs_unchanged_behind_the_cascade():
    res = evaluate(decider=Cascade(SMALL, LARGE, 0.8))
    assert res["metrics"]["routing_accuracy"] == 1.0 and res["metrics"]["policy_violations"] == 0


def test_cascade_gate_numbers():
    c = evaluate_cascade()
    assert c["operating"]["accuracy"] >= c["gate"]["cascade_accuracy"]
    assert c["cost_vs_large"] <= c["gate"]["max_cost_vs_large"]
