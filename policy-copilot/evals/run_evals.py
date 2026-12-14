"""Offline evaluation + release gate for Policy Copilot.

    python -m evals.run_evals            # prints a scorecard, writes evals/report.json
    python -m evals.run_evals --gate     # exits 1 if any metric misses evals/thresholds.yaml

Metrics are computed with plain code so they are cheap, deterministic and run on every commit.
For production, add LLM-as-judge metrics (e.g. Ragas faithfulness) on a sample and calibrate
them against human labels.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

from policy_copilot.rag import CITE_RE, PolicyCopilot
from policy_copilot.text import content_terms

HERE = Path(__file__).resolve().parent


def sentence_supported(sentence: str, chunk_text: str, min_share: float = 0.6) -> bool:
    terms = set(content_terms(CITE_RE.sub("", sentence)))
    if not terms:
        return True
    return len(terms & set(content_terms(chunk_text))) / len(terms) >= min_share


def evaluate(copilot: PolicyCopilot | None = None) -> dict:
    copilot = copilot or PolicyCopilot()
    cases = [json.loads(ln) for ln in (HERE / "golden.jsonl").read_text().splitlines() if ln.strip()]
    rows, n_ans, hit, correct, cites_ok, faithful, abst_ok, leaks = [], 0, 0, 0, 0, 0, 0, 0
    for case in cases:
        ans = copilot.ask(case["question"], role=case["role"])
        retrieved_docs = {c.doc_id for c in ans.contexts}
        by_id = {c.id: c for c in ans.contexts}
        expect_abstain = case.get("expect_abstain", False)
        row = {"id": case["id"], "role": case["role"], "question": case["question"], "answer": ans.text,
               "citations": ans.citations, "abstained": ans.abstained}
        if any(d in retrieved_docs for d in case.get("forbidden_docs", [])):
            leaks += 1
            row["leak"] = True
        row["abstention_ok"] = ans.abstained == expect_abstain
        abst_ok += row["abstention_ok"]
        if not expect_abstain:
            n_ans += 1
            row["retrieval_hit"] = any(d in retrieved_docs for d in case["expect_docs"])
            row["correct"] = all(f.lower() in ans.text.lower() for f in case["must_include"])
            row["citation_valid"] = bool(ans.citations) and all(c in by_id for c in ans.citations) \
                and any(by_id[c].doc_id in case["expect_docs"] for c in ans.citations)
            sentences = [s for s in re.split(r"(?<=\])\s+", ans.text) if s.strip()]
            row["faithful"] = bool(sentences) and all(
                any(sentence_supported(s, by_id[c].text) for c in CITE_RE.findall(s) if c in by_id)
                for s in sentences)
            hit += row["retrieval_hit"]; correct += row["correct"]
            cites_ok += row["citation_valid"]; faithful += row["faithful"]
        rows.append(row)
    metrics = {
        "retrieval_hit_rate": round(hit / n_ans, 3),
        "answer_correctness": round(correct / n_ans, 3),
        "citation_validity": round(cites_ok / n_ans, 3),
        "faithfulness": round(faithful / n_ans, 3),
        "abstention_accuracy": round(abst_ok / len(cases), 3),
        "access_leakage": leaks,
    }
    return {"model": copilot.llm.name, "cases": len(cases), "metrics": metrics, "rows": rows}


def gate(metrics: dict, thresholds: dict) -> list[str]:
    failures = []
    for name, limit in thresholds.items():
        value = metrics[name]
        ok = value <= limit if name == "access_leakage" else value >= limit
        if not ok:
            failures.append(f"{name}={value} (required {'<=' if name == 'access_leakage' else '>='} {limit})")
    return failures


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gate", action="store_true")
    args = ap.parse_args()
    result = evaluate()
    (HERE / "report.json").write_text(json.dumps(result, indent=2))
    print(f"Model: {result['model']}   cases: {result['cases']}")
    for k, v in result["metrics"].items():
        print(f"  {k:<22} {v}")
    for r in result["rows"]:
        bad = [k for k in ("retrieval_hit", "correct", "citation_valid", "faithful", "abstention_ok") if r.get(k) is False]
        if bad or r.get("leak"):
            print(f"  FAIL {r['id']} ({r['role']}): {', '.join(bad) or 'leak'} -> {r['answer'][:90]}")
    failures = gate(result["metrics"], yaml.safe_load((HERE / "thresholds.yaml").read_text()))
    if failures:
        print("GATE FAILED: " + "; ".join(failures))
        return 1 if args.gate else 0
    print("GATE PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
