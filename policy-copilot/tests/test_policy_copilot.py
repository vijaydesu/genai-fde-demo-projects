import pytest
from fastapi.testclient import TestClient

from evals.run_evals import evaluate, gate
from policy_copilot.ingest import load_corpus
from policy_copilot.llm import ABSTAIN, MockLLM
from policy_copilot.rag import PolicyCopilot


@pytest.fixture(scope="module")
def copilot():
    return PolicyCopilot(llm=MockLLM())


def test_chunks_have_ids_and_access():
    chunks = load_corpus()
    assert len(chunks) >= 15
    assert all("#" in c.id for c in chunks)
    assert {"hr"} == set(next(c for c in chunks if c.doc_id == "compensation").access)


def test_answer_has_valid_citation(copilot):
    ans = copilot.ask("What is the hotel limit per night in London?")
    assert "$350" in ans.text
    assert ans.citations == ["travel-expense#hotels"]


def test_access_control_blocks_restricted_docs(copilot):
    ans = copilot.ask("What is the merit budget this year?", role="employee")
    assert ans.abstained
    assert all(c.doc_id != "compensation" for c in ans.contexts)


def test_hr_can_see_hr_docs(copilot):
    assert "4%" in copilot.ask("What is the merit budget this year?", role="hr").text


def test_abstains_when_not_covered(copilot):
    assert copilot.ask("Can I bring my dog to work on Fridays?").text == ABSTAIN


def test_hallucinated_citations_are_dropped(copilot):
    class LyingLLM:
        name = "lying"
        def complete(self, system, prompt):
            return "The limit is $9,999. [made-up#section]"
    ans = PolicyCopilot(llm=LyingLLM()).ask("What is the hotel limit per night in London?")
    assert ans.abstained and ans.citations == []


def test_eval_gate_passes():
    result = evaluate(PolicyCopilot(llm=MockLLM()))
    import pathlib

    import yaml
    thresholds = yaml.safe_load((pathlib.Path("evals") / "thresholds.yaml").read_text())
    assert gate(result["metrics"], thresholds) == []


def test_api():
    from policy_copilot.api import app
    client = TestClient(app)
    assert client.get("/health").json()["status"] == "ok"
    r = client.post("/ask", json={"question": "How much is the daily meal per diem?"}, headers={"X-User-Role": "employee"})
    assert r.status_code == 200 and "$75" in r.json()["answer"]
    r = client.post("/ask", json={"question": "What is the merit budget this year?"}, headers={"X-User-Role": "employee"})
    assert r.json()["abstained"] is True
