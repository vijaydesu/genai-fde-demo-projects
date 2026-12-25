# Project 1 · Policy Copilot

> Part of [**GenAI FDE demo projects**](../README.md) · run everything below from this folder (`cd policy-copilot`) · CI: [`.github/workflows/policy-copilot.yml`](../.github/workflows/policy-copilot.yml) · 13 tests + eval gate, all offline, no API key needed

A permission-aware RAG assistant that answers employee policy questions with citations,
says "I don't know" when it should, and ships behind an evaluation gate.

**Concepts you practice:** RAG pipeline, chunking, hybrid search (BM25 + vectors), reciprocal
rank fusion, reranking, query rewriting, permission-aware retrieval, prompt and context
engineering, citation checking, abstention, offline evals, CI release gates.

```
question + role ─► ACL filter ─► BM25 ┐
                                 ├─► RRF fusion ─► rerank ─► gate ─► prompt ─► LLM ─► citation check ─► answer
                      vectors ───┘                         (abstain if weak)
```

## Frameworks and technologies

Versions are the ones locked in `uv.lock` (December 2026).

| Layer | Technology | Used for |
|---|---|---|
| Runtime and tooling | **Python 3.14** · **uv 0.14** (env, lockfile) · **ruff 0.17** (lint) | isolated, reproducible environment |
| API | **FastAPI 0.168** + **Uvicorn 0.58** | `POST /ask` with role header |
| Typed contracts | **Pydantic 2.14** (`extra="forbid"`) | request/response validation |
| Retrieval | **BM25** + **TF-IDF vectors (NumPy 2.5)** fused with **reciprocal rank fusion** | hybrid search over 7 policies |
| Access control | metadata ACL filter **before** retrieval | role-aware answers (employee, manager, finance, hr) |
| Model (optional) | **Anthropic SDK 2.25** (Claude) or **OpenAI SDK 3.76**; `MockLLM` offline | answer writing with citations |
| Config | **PyYAML 6** (`thresholds.yaml`) | release thresholds |
| Evaluation | **pytest 9.2** + **HTTPX** test client, 18-case golden set | eval gate in CI |
| CI | **GitHub Actions** + `astral-sh/setup-uv` | lint, tests, gate |

## Run it (no API key needed)

```bash
uv sync                     # own .venv, Python 3.14, locked deps
uv run python -m policy_copilot "How many PTO days can I carry over?"            # CLI
uv run python -m policy_copilot "What is the merit budget this year?" --role hr   # HR-only doc
uv run uvicorn policy_copilot.api:app --reload                                    # API on :8000
curl -s localhost:8000/ask -H 'X-User-Role: employee' -H 'Content-Type: application/json' \
     -d '{"question":"What is the hotel limit per night in London?"}'
uv run pytest -q                                   # 13 tests (incl. data-integrity checks)
uv run python -m evals.run_evals --gate            # scorecard + release gate
```

With no key the project uses `MockLLM`, a deterministic extractive answerer, so everything
runs offline and in CI. To use a real model:

```bash
export ANTHROPIC_API_KEY=...        # or OPENAI_API_KEY=...
export LLM_MODEL=claude-sonnet-5-6  # optional
uv run python -m evals.run_evals --gate    # same gate, real model
```

## Environment (uv)

Each project is its own uv project with its own virtual environment (`.venv/`), pinned Python
(`.python-version` → 3.14) and a lockfile (`uv.lock`), so projects never share or fight over packages.

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh   # once; or: brew install uv / pipx install uv
uv sync                                          # creates .venv, installs Python 3.14 if missing, installs locked deps + dev group
uv sync --extra llm                              # add the real-model SDKs (only needed with an API key)
uv run ruff check .                              # lint
uv lock --upgrade && uv sync                     # move every dependency to its newest release
```

`uv run <cmd>` runs inside the project's `.venv` without activating it.

## Test data

All data ships in `data/` and is described in [`data/README.md`](data/README.md). `tests/test_data.py` fails the build if the data and the eval set drift apart.

## Layout

| Path | What it does |
|---|---|
| `data/policies/*.md` | 7 policies with front matter (`access: [all]`, `[finance, manager]`, `[hr]`) |
| `policy_copilot/ingest.py` | Markdown → section chunks with citable ids and access lists |
| `policy_copilot/retrieval.py` | ACL filter, BM25, TF-IDF vectors (swap for real embeddings), RRF, reranker |
| `policy_copilot/text.py` | Tokenizer, stopwords, light stemming, query-rewrite glossary |
| `policy_copilot/rag.py` | System prompt, context building, retrieval gate, citation validation |
| `policy_copilot/llm.py` | Provider layer: Anthropic, OpenAI or offline `MockLLM` |
| `policy_copilot/api.py` | FastAPI service (`/ask`, `/health`) |
| `evals/golden.jsonl` | 18 test questions incl. access-control and unanswerable cases |
| `evals/run_evals.py` | Retrieval hit rate, correctness, citation validity, faithfulness, abstention, leakage |
| `evals/thresholds.yaml` | Release gate |
| `../.github/workflows/policy-copilot.yml` | CI (at the repository root): lint, tests, gate on every push that touches this folder |
| `tests/test_claude_adapter.py` | The Claude adapter against a fake SDK: room for thinking, text read by block type, truncated replies refused |

## What the evals caught while building this

The first eval run failed two cases, which is exactly what evals are for:

* **q08** "What is the minimum password length?" → abstained. The policy says "at least 14
  characters long": no word overlap with *minimum* or *length*. Fix: a query-rewriting step
  (`SYNONYMS` in `text.py`).
* **q18** a manager asked "When are salary reviews?" and got an answer about *tax and
  immigration review* from another policy. Fix: a stricter retrieval gate (more than half of
  the question's terms must be covered) so weak matches abstain instead of guessing.

## Exercises

1. Replace `TfidfEmbedder` with a real embedding model and compare the scorecard.
2. Add 10 questions from a new policy and watch which metric moves.
3. Add an LLM-as-judge faithfulness score and compare it with the rule-based one on 20 answers.
4. Store chunks in pgvector or a managed vector DB; keep the ACL filter in the query.
5. Read the role from a signed JWT instead of a header.
