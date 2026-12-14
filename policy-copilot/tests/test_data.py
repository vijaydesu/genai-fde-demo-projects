"""Test data integrity: the data set is complete and consistent with the eval set."""
import json
from pathlib import Path

from policy_copilot.ingest import load_corpus

ROOT = Path(__file__).resolve().parent.parent
ROLES = {"employee", "manager", "finance", "hr"}


def golden():
    return [json.loads(x) for x in (ROOT / "evals" / "golden.jsonl").read_text().splitlines() if x.strip()]


def test_every_policy_parses_with_access_and_sections():
    chunks = load_corpus()
    docs = {c.doc_id for c in chunks}
    assert len(docs) == 7
    assert all(c.access and set(c.access) <= ROLES | {"all"} for c in chunks)


def test_golden_set_references_real_documents_and_roles():
    docs = {c.doc_id for c in load_corpus()}
    for case in golden():
        assert case["role"] in ROLES, case["id"]
        for d in case.get("expect_docs", []) + case.get("forbidden_docs", []):
            assert d in docs, (case["id"], d)
        assert case.get("expect_abstain") or case.get("must_include"), case["id"]


def test_every_restricted_document_has_an_access_control_case():
    restricted = {c.doc_id for c in load_corpus() if "all" not in c.access}
    covered = {d for case in golden() for d in case.get("forbidden_docs", [])}
    assert restricted <= covered
