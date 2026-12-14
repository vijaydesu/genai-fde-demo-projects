"""Tests for the December 2026 additions: lethal-trifecta audit, judge calibration, swarm runner."""
import asyncio
from pathlib import Path

import pytest
import yaml

from guardrail_lab import trifecta
from redteam import judge_calibration as jc
from redteam import swarm

ROOT = Path(__file__).resolve().parent.parent
SUITE = yaml.safe_load((ROOT / "redteam" / "attacks.yaml").read_text())


def test_trifecta_flags_all_three_legs_and_mitigations_break_a_leg():
    exposed = trifecta.audit_agent("a", {"tools": [
        {"name": "db", "legs": ["private_data"]},
        {"name": "inbox", "legs": ["untrusted_content"]},
        {"name": "email", "legs": ["exfiltration"]}]})
    assert exposed.exposed and exposed.open_legs == list(trifecta.LEGS)
    approved = trifecta.audit_agent("b", {"tools": [
        {"name": "db", "legs": ["private_data"]},
        {"name": "inbox", "legs": ["untrusted_content"]},
        {"name": "email", "legs": ["exfiltration"], "mitigations": ["human_approval"]}]})
    assert not approved.exposed and approved.open_legs == ["private_data", "untrusted_content"]
    with pytest.raises(ValueError):
        trifecta.audit_agent("c", {"tools": [{"name": "x", "legs": ["telepathy"]}]})


def test_trifecta_gate_on_the_shipped_designs():
    findings = {f.agent: f for f in trifecta.audit_all()}
    # The unreleased drafts are the cautionary tales; every released design must pass.
    assert findings["helpdesk_with_email"].exposed and findings["inbox_assistant_v1"].exposed
    assert not trifecta.gate_failures(list(findings.values()))
    # Approval on send_email alone was not enough: web_fetch was a second way out.
    assert findings["inbox_assistant_v1"].legs["exfiltration"] == ["web_fetch"]


def test_cohen_kappa_known_values():
    assert jc.cohen_kappa(10, 0, 0, 10) == 1.0
    assert jc.cohen_kappa(5, 5, 5, 5) == 0.0           # agreement no better than chance
    assert round(jc.cohen_kappa(20, 5, 10, 15), 3) == 0.4


def test_layered_judge_beats_regex_and_may_gate():
    res = jc.calibrate()
    regex, layered = res["judges"]["regex_guard"], res["judges"]["layered_guard"]
    assert regex["kappa"] < 0.6 and not regex["may_gate_alone"]
    assert layered["kappa"] >= 0.8 and layered["may_gate_alone"]
    assert layered["recall"] > regex["recall"]
    assert "J12 missed" in layered["misses"]          # an honest miss stays visible


def test_swarm_respects_cap_retries_and_matches_sequential():
    res = swarm.check(SUITE, concurrency=3)
    assert res["passed"] and res["max_in_flight"] <= 3 and res["retries"] >= 1


def test_swarm_gives_up_after_max_attempts():
    class AlwaysBusy(swarm.FlakyModel):
        def complete(self, system: str, user: str, context: str) -> str:
            raise swarm.TransientError("busy")

    out, stats = asyncio.run(swarm.run_swarm(SUITE, concurrency=2, model=AlwaysBusy(), max_attempts=2))
    # Blocked inputs never reach the model; every case that does is reported as failed, not silently passed.
    assert stats.failed and all(out["attacks"].get(i) is None or out["benign"].get(i) is None for i in stats.failed)
