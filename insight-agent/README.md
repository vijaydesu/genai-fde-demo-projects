# Project 5 · Insight Agent (agentic RAG)

> Part of [**GenAI FDE demo projects**](../README.md) · run everything below from this folder (`cd insight-agent`) · CI: [`.github/workflows/insight-agent.yml`](../.github/workflows/insight-agent.yml) · 18 tests + eval gate, all offline, no API key needed

An agent that answers operational questions by deciding, step by step, **where** to look:
incident reports (documents), a service dependency graph, and a customer database (SQL).
It grades what it retrieves, rewrites weak queries, stops when it has enough, and verifies
that every name and number in its answer comes from the evidence. A naive one-shot RAG
baseline runs on the same questions so you can see exactly where agentic RAG earns its cost.

> "What is the total ARR of customers affected by INC-301?"
> → read the incident report (payments was hit) → walk the graph (checkout and public-api
> depend on payments) → query customers using those services → **$2,623,000 across 8 customers**,
> with citations `[doc:INC-301] [graph] [sql]`. Naive RAG answers "Affected services: payments".

## Frameworks and technologies

Versions are the ones locked in `uv.lock` (December 2026).

| Layer | Technology | Used for |
|---|---|---|
| Runtime and tooling | **Python 3.14** · **uv 0.14** · **ruff 0.17** | isolated, reproducible environment |
| Agent orchestration | **LangGraph 1.3** (`StateGraph`, conditional edges, loop, recursion limit) | plan → decide → act → grade loop, answer → verify |
| Tool protocol | **MCP Python SDK 2.4** (`MCPServer`, `Client`, stdio transport) | knowledge server with 5 tools, usable from any MCP client |
| Document retrieval | **BM25 + TF-IDF vectors (NumPy 2.5)** fused with **reciprocal rank fusion** | hybrid search over incident reports, architecture docs, runbooks |
| Graph retrieval | **GraphRAG-lite**: entity/relation graph (JSON) + breadth-first traversal | "who depends on this service", transitively |
| Structured retrieval | **SQLite**, read-only URI mode + `set_authorizer` | text-to-SQL over customers, with writes and other tables refused |
| Typed contracts | **Pydantic 2.14** (`Plan`, `ToolCall`) | planner and tool-choice outputs validated before use |
| Model (optional) | **Claude via Anthropic SDK 2.25** (`ClaudePolicy`) | real planning and answer writing when `ANTHROPIC_API_KEY` is set |
| Evaluation | **pytest 9.2**, YAML question set, naive-vs-agent comparison | 18 tests + a release gate |
| CI | **GitHub Actions** + `astral-sh/setup-uv` | tests, gate, end-to-end run over a real MCP stdio connection |

## Topics covered

* **Agentic RAG**: retrieval as tools the agent chooses, multi-hop reasoning across sources
* **Query planning and decomposition** into a typed plan
* **Routing between sources**: documents vs graph vs SQL
* **Relevance grading** and **query rewriting** when results are weak
* **GraphRAG** for relationship questions; **text-to-SQL** for aggregates
* **Groundedness verification** and **abstention** ("I don't know")
* **Stop rules** (tool budget, rewrite limit) and **tool allowlisting**
* **Security**: model-written SQL treated as untrusted output (OWASP LLM10), read-only data access, write requests refused
* **Evals**: naive vs agentic accuracy, cost in tool calls, grounded rate, CI gate

## Run it (no API key needed)

```bash
uv sync                     # own .venv, Python 3.14, locked deps
uv run python -m insight_agent.run --demo                    # 5 questions, naive vs agentic, over MCP stdio
uv run python -m insight_agent.run "Which customers were affected by INC-301?"   # with full trace
uv run pytest -q                                             # 18 tests (incl. data-integrity checks)
uv run python -m evals.run_evals --gate                      # 12 questions, both systems
```

Result on the offline policy: naive RAG 33% correct, agentic RAG 100%, every answer grounded,
2.6 tool calls per question on average (naive: 1.75).

`MockPolicy` is a scripted, deterministic stand-in for the LLM that follows the same typed
contract (plan, next tool call, answer). Everything else (MCP server, LangGraph loop, retrieval,
grading, SQL guard, verifier, evals) runs for real. Set `ANTHROPIC_API_KEY` to let Claude plan.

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
| `insight_agent/knowledge.py` | Hybrid doc search, service graph, read-only SQL with authorizer |
| `insight_agent/knowledge_server.py` | MCP server: `search_docs`, `read_doc`, `graph_neighbors`, `sql_schema`, `sql_query` |
| `insight_agent/policy.py` | Typed `Plan` and `ToolCall`; `MockPolicy` and `ClaudePolicy` |
| `insight_agent/agent.py` | LangGraph loop, gateway, grading, groundedness verifier |
| `insight_agent/naive.py` | One-shot RAG baseline |
| `evals/questions.yaml` | 12 questions from 1 to 6 hops, plus abstain and refuse cases |
| `data/` | 3 incident reports, architecture doc, runbook, dependency graph, 12 customers |
| `tests/test_claude_adapter.py` | The Claude adapter against a fake SDK: room for thinking, text read by block type, truncated replies refused |

## Exercises

1. Turn on `ClaudePolicy` and compare tool calls per question with the scripted policy.
2. Replace the curated graph with one extracted from the docs by an LLM; measure what changes.
3. Add a "web" source (vendor status pages) and a rule for when the agent may use it.
4. Add an LLM relevance grader next to the coverage rule and compare their decisions.
5. Plant an instruction inside an incident report and make sure the agent treats it as data.
