# GenAI FDE demo projects

Nine small, runnable projects that show the skills a **Forward Deployed Engineer (FDE)** and a
**GenAI Architect** use to ship AI into a business: retrieval you can trust, agents with humans in the
loop, security and governance, multi-agent routing, agent memory, model routing and agent identity.

Every project runs **offline with no API key**. A deterministic stand-in model takes the place of
the LLM, so every test, eval and release gate is repeatable in CI. Set `ANTHROPIC_API_KEY` (or
`OPENAI_API_KEY` where supported) and the same code calls a real model.

| | |
|---|---|
| Projects | 9, each its own [uv](https://docs.astral.sh/uv/) project with its own `.venv` and `uv.lock` |
| Tests | **193** automated tests, all passing |
| Release gates | 9, one per project, each run in CI |
| Toolchain | Python 3.14 · uv 0.14 · ruff 0.17 · pytest 9.2 (pyright 1.1 in Guardrail Lab) |
| Last verified | January 1, 2027: relocked with `uv lock --upgrade` under uv 0.14.0 (FastAPI 0.168.4 → 0.170.9, NumPy 2.5.5 → 2.6.0, OpenAI SDK 3.76.1 → 3.77.0, bm25s 0.3.17 → 0.3.18; Anthropic SDK 2.25, MCP Python SDK 2.4.1 and LangGraph 1.3.6 unchanged); all 193 tests and nine gates pass on Python 3.14.11 (pyright 0 errors in Guardrail Lab), and the tests also pass on Python 3.15.3. Memory Controller gained retest before credit |

## The projects

| # | Project | What it does | You practice | Tests | Gate result (offline model) |
|---|---|---|---|---|---|
| 1 | [Policy Copilot](policy-copilot/) | Answers HR and expense questions over company policies, with citations and role-based access | Hybrid search (BM25 + vectors + rank fusion), permission-aware retrieval, abstention, RAG evals, FastAPI | 13 | 18 cases: retrieval, correctness, citations, faithfulness and abstention all 1.0; leakage 0 |
| 2 | [Invoice Agent](invoice-agent/) | Clears invoice exceptions like an accounts-payable analyst, with human approval above a limit | LangGraph state graph, durable checkpoints, human-in-the-loop interrupts, an MCP server, harness budgets, autonomy levels | 14 | Verifier loop, budget stop rule, allowlist; approvals survive a process restart |
| 3 | [Guardrail Lab](guardrail-lab/) | Attacks a refund-capable assistant, then defends it and gates releases | OWASP LLM and Agentic Top 10, prompt injection, tool policy, red teaming, lethal-trifecta audit, judge calibration (Cohen's kappa), swarm runs, AI system card | 20 | Attack success 100% → 0%, benign 4/4; layered judge kappa 0.83 vs 0.42 |
| 4 | [Commerce Concierge](commerce-concierge/) | A multi-agent shopping assistant: search, cart, orders, returns, restock alerts | Supervisor routing with typed decisions, decision cascades with calibration, signed agent-to-agent messages, guarded memory, event loops | 23 | 15 multi-turn cases: routing 1.0, task success 1.0, policy violations 0; cascade 0.958 accuracy at 55% of the large-model cost |
| 5 | [Insight Agent](insight-agent/) | Answers operational questions by choosing between documents, a dependency graph and read-only SQL | Agentic RAG, GraphRAG-lite, safe text-to-SQL, MCP tools, LangGraph | 18 | 12 questions: agent 100% vs naive RAG 33%, all answers grounded |
| 6 | [Long-Doc Bake-off](long-doc-bakeoff/) | Compares four ways to find answers in one long report | BM25 baseline, chunk-and-embed, hybrid + rerank, an embedding-free navigator agent over MCP, McNemar test | 18 | 20 questions: navigator 100%, BM25 65%, chunk-and-embed 45% |
| 7 | [Memory Controller](memory-controller/) | Learns when an agent should skip, retrieve, re-query, reuse or merge memory, checks doubtful lessons against their evidence and retests a fix before crediting it | Contextual bandit (UCB), reward design, evidence-linked memory, gain vs regression, fix credit | 32 | Controller 100% vs fixed top-3 84%; trace-linked memory 92% with 0 regressions; false credit for fixes 21% → 4% after retesting (simulated) |
| 8 | [Plan–Execute Router](plan-execute-router/) | A strong model plans, a cheap model executes, work is handed back when it gets hard | Typed plans, hand-back rules, approval tiers, OpenTelemetry traces, cost per solved task | 18 | 11/12 solved at 64% of the strong model's cost per solved task |
| 9 | [Agent Passport Gateway](agent-passport-gateway/) | One gateway gives each agent run an identity, a budget and session-aware guardrails, and checks what each action will do before it runs | Signed short-lived tokens, spend ledgers, redaction, a multi-turn attack guard, policy as code, action oversight, audit log, FastAPI | 37 | 20/20 attacks blocked (6/6 multi-turn) vs 14/20 for a per-message guard; 0 false blocks. Oversight stops 12/12 harmful action runs (policy file alone 0/12), interrupts 1/12 normal |

Each project README has the full story: concepts, an architecture sketch, a frameworks table,
how to run it, its test data, the layout and exercises.

## Quick start

```bash
# 1. Install uv once (it also installs Python 3.14 when a project asks for it)
curl -LsSf https://astral.sh/uv/install.sh | sh        # or: brew install uv / pipx install uv

# 2. Pick a project; each folder is independent
cd guardrail-lab
uv sync                                    # creates .venv from uv.lock
uv run pytest -q                           # tests, incl. data-integrity checks
uv run python -m redteam.run_redteam --gate

# 3. Optional: a real model
uv sync --extra llm
export ANTHROPIC_API_KEY=...               # then rerun the same commands
```

The run and gate commands for each project:

| Project | Gate command (run inside the folder) |
|---|---|
| policy-copilot | `uv run python -m evals.run_evals --gate` |
| invoice-agent | `uv run python -m invoice_agent.run reset && uv run python -m invoice_agent.run process` |
| guardrail-lab | `uv run python -m redteam.run_redteam --gate` |
| commerce-concierge | `uv run python -m evals.run_evals --gate` |
| insight-agent | `uv run python -m evals.run_evals --gate` |
| long-doc-bakeoff | `uv run python -m evals.run_evals --gate --json reports/bakeoff.json` |
| memory-controller | `uv run python -m evals.run_evals --gate --json reports/memory.json` |
| plan-execute-router | `uv run python -m evals.run_evals --gate --json reports/router.json` |
| agent-passport-gateway | `uv run python -m evals.run_evals --gate --json reports/gateway.json` |

To run all nine from the repository root:

```bash
for p in */; do (cd "$p" && uv sync -q && uv run ruff check . && uv run pytest -q) || echo "FAILED: $p"; done
```

## Concepts → projects

| Concept | Where to see it |
|---|---|
| RAG: hybrid search, reranking, citations, abstention | 1, 5, 6 |
| Retrieval baselines and significance tests | 6 |
| Agents with tools, verifiers and stop rules | 2, 5, 8 |
| Durable state and human approval | 2 |
| Model Context Protocol (MCP) servers and clients | 2, 5, 6 |
| Multi-agent routing and typed decisions | 4, 8 |
| Decision cascades and confidence calibration (ECE, Brier) | 4 |
| Agent memory: learned control and evidence links | 4, 7 |
| Retesting a fix before crediting it | 7 |
| Security: OWASP LLM and Agentic Top 10, red teaming | 3, 9 |
| Lethal-trifecta design audit | 3 |
| Evals as release gates; judges calibrated against human labels | all; 3 |
| Agent identity, budgets and policy as code | 9 |
| Action oversight: judging what a command does before it runs | 9 |
| Cost per solved task and model routing | 7, 8 |
| Governance: AI system card, autonomy levels, EU AI Act fields | 3 |

## Repository layout

```
.github/workflows/<project>.yml   CI for one project; runs only when that folder changes
<project>/
  README.md                       what it is, how it works, how to run it, exercises
  pyproject.toml, uv.lock         dependencies, pinned
  .python-version                 3.14
  <package>/                      the code
  data/ + data/README.md          test data, and which test or eval uses each file
  evals/ or redteam/              the evaluation suite and its release gate
  tests/                          pytest, including data-integrity checks
```

## Continuous integration

GitHub only runs workflows from `.github/workflows/` at the repository root, so each project has
its own workflow there. It runs inside the project folder and only when files in that folder (or
the workflow) change. You can also start any of them by hand from the Actions tab. Each one creates
the environment from `uv.lock`, lints, runs the tests and runs the project's release gate. Guardrail
Lab also type-checks with pyright against the real Anthropic SDK.

## Verification and limits

- Every project was rebuilt from scratch in a clean folder and passed `uv lock --upgrade`,
  `uv sync`, ruff, pytest and its gate on December 13, 2026, and again after the December 18,
  December 25 and January 1 relocks under uv 0.14.0.
- **No real model was called while testing.** Results above come from the offline stand-in
  models, which are built so that the comparisons are meaningful, not to estimate real accuracy.
  Run the gates with your own API key before quoting a number.
- The Claude adapters are type-compatible with Anthropic SDK 2.25 (called against an unreachable endpoint) and
  each has tests with a fake SDK. That checks arguments and reply handling, not the model's answers.
- All people, orders, invoices and customers in `data/` are fictitious.

## Updating dependencies

```bash
cd <project>
uv lock --upgrade && uv sync               # newest releases
uv run ruff check . && uv run pytest -q    # then the gate
```

If everything passes, raise the `>=` floors in `pyproject.toml` to the versions that passed.
