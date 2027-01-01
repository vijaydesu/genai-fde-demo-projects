"""Retest a fix before crediting it (memctl/fixes.py)."""
import pytest

from memctl.fixes import EDIT_RUNS, PARENT_RUNS, credit, evaluate, expected_pass_rate, judge, load_cases


def scripted(*outcomes: bool):
    """A version of the agent that returns these outcomes in order, and fails the test if run too often."""
    it = iter(outcomes)
    return lambda: next(it)


def test_credit_needs_a_clean_reversal_on_both_sides():
    assert credit([False] * 3, [True] * 2) == "fix"
    assert credit([True] * 3, [False] * 2) == "regression"
    assert credit([False, True, False], [True, True]) == "unconfirmed"  # the old version sometimes passed
    assert credit([False] * 3, [True, False]) == "unconfirmed"          # the fix did not repeat
    assert credit([False], [True, True]) == "unconfirmed"               # one failure is not a history
    assert credit([False, False], [False, False]) == "unconfirmed"


def test_an_old_version_that_passes_on_retry_gets_no_credit():
    lucky = (scripted(False, True), scripted(True, True))
    assert judge("confirmed", *lucky) == (False, 4)
    assert judge("first-success", scripted(False), scripted(True)) == (True, 2)  # the diary would have believed it


def test_confirmed_stops_early_and_costs_at_most_five_runs():
    assert judge("confirmed", scripted(False), scripted(True, False)) == (False, 3)
    assert judge("confirmed", scripted(False, False, False), scripted(True, True)) == (True, PARENT_RUNS + EDIT_RUNS)


def test_nothing_to_credit_without_a_failure_then_a_pass():
    assert judge("confirmed", scripted(True), scripted(True)) is None
    assert judge("confirmed", scripted(False), scripted(False)) is None
    with pytest.raises(ValueError, match="unknown policy"):
        judge("vibes", scripted(False), scripted(True))


def test_two_failures_are_not_proof_of_zero():
    assert expected_pass_rate(0, 2) == pytest.approx(1 / 6)
    assert expected_pass_rate(3, 6) == pytest.approx(0.5)
    with pytest.raises(ValueError):
        expected_pass_rate(3, 2)


def test_simulation_agrees_with_the_exact_odds():
    """Given an apparent fix, `confirmed` needs 2 more failures and 1 more pass: (1-before)^2 * after."""
    cases = [c for c in load_cases() if c.kind == "partial"]
    weight = [(1 - c.before) * c.after for c in cases]  # how often each case shows up as an apparent fix
    exact = sum(w * (1 - c.before) ** 2 * c.after for w, c in zip(weight, cases, strict=True)) / sum(weight)
    assert evaluate(trials=4000)["policies"]["confirmed"]["partial_found"] == pytest.approx(exact, abs=0.02)


def test_retesting_cuts_false_credit_but_misses_partial_gains():
    p = evaluate()["policies"]
    first, conf, h2h = p["first-success"], p["confirmed"], p["head-to-head"]
    assert conf["false_credit"] < first["false_credit"] / 3
    assert conf["real_found"] >= 0.75 and conf["partial_found"] < 0.5
    assert first["runs_per_fix"] < conf["runs_per_fix"] < h2h["runs_per_fix"]
