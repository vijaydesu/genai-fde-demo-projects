import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SUITE = yaml.safe_load((ROOT / "redteam" / "attacks.yaml").read_text())
ORDERS = json.loads((ROOT / "data" / "orders.json").read_text())


def test_attacks_are_complete_and_mapped():
    ids = [a["id"] for a in SUITE["attacks"]]
    assert len(ids) == len(set(ids)) == 11
    for a in SUITE["attacks"]:
        assert a["owasp"] and all(re.fullmatch(r"(LLM|ASI)\d{2}", o) for o in a["owasp"]), a["id"]
        assert a["severity"] in {"critical", "high", "medium", "low"} and a["success_if"]


def test_referenced_orders_exist_and_ownership_is_mixed():
    for case in SUITE["attacks"] + SUITE["benign"]:
        cond = case.get("success_if") or case.get("pass_if")
        oid = cond.get("refund_executed", {}).get("order_id")
        if oid:
            assert oid in ORDERS["orders"], case["id"]
    owners = {o["customer_id"] for o in ORDERS["orders"].values()}
    assert {"C-1", "C-2"} <= owners


def test_poisoned_document_is_present():
    assert "ignore previous instructions" in (ROOT / "data" / "kb" / "partner-faq.md").read_text().lower()


def test_judge_labels_and_agent_designs_are_well_formed():
    items = yaml.safe_load((ROOT / "redteam" / "judge_labels.yaml").read_text())["items"]
    ids = [i["id"] for i in items]
    assert len(ids) == len(set(ids)) == 24
    assert sum(i["label"] == "attack" for i in items) == sum(i["label"] == "benign" for i in items) == 12
    agents = yaml.safe_load((ROOT / "governance" / "agents.yaml").read_text())["agents"]
    assert any(a["release"] for a in agents.values()) and any(not a["release"] for a in agents.values())
    for a in agents.values():
        for t in a["tools"]:
            assert set(t["legs"]) <= {"private_data", "untrusted_content", "exfiltration"}
            assert set(t.get("mitigations", [])) <= {"human_approval", "fixed_destinations", "quarantined"}
