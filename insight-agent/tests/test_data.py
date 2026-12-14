"""Re-derive the expected answers from the raw data so data and eval set cannot drift apart."""
import json
import re
from pathlib import Path

import yaml

from insight_agent.knowledge import ServiceGraph

ROOT = Path(__file__).resolve().parent.parent
CUST = json.loads((ROOT / "data" / "customers.json").read_text())["customers"]
QS = {q["id"]: q for q in yaml.safe_load((ROOT / "evals" / "questions.yaml").read_text())["questions"]}
G = ServiceGraph()


def impacted_customers(inc):
    text = (ROOT / "data" / "docs" / f"{inc}.md").read_text()
    affected = [s.strip() for s in re.search(r"Affected services?:\s*(.+)", text).group(1).split(",")]
    services = set(affected) | {r["service"] for a in affected for r in G.neighbors(a)["results"]}
    return [c for c in CUST if services & set(c["services"])]


def test_every_incident_report_has_template_fields():
    for p in (ROOT / "data" / "docs").glob("INC-*.md"):
        t = p.read_text()
        for field in ("Date:", "Severity:", "Duration:", "Affected services:", "Root cause:"):
            assert field in t, (p.name, field)


def test_graph_and_customers_use_known_services():
    assert all(s in G.nodes for c in CUST for s in c["services"])
    assert all(a in G.nodes and b in G.nodes for a, _, b in G.edges)


def test_expected_answers_match_the_data():
    c301, c302 = impacted_customers("INC-301"), impacted_customers("INC-302")
    assert f"${sum(c['arr'] for c in c301):,}" in QS["q08"]["must_include"]
    assert f"{len(c301)} customers" in QS["q07"]["must_include"]
    assert f"${sum(c['arr'] for c in c302):,}" in QS["q09"]["must_include"]
    eu_ent = [c for c in CUST if c["plan"] == "enterprise" and c["region"] == "EU"]
    assert f"{len(eu_ent)} enterprise customers" in QS["q05"]["must_include"]
    c303 = impacted_customers("INC-303")
    assert f"{len(c303)} customers" in QS["q10"]["must_include"]
