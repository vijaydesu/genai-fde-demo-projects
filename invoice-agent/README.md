# Project 2 · Invoice Exception Agent

> Part of [**GenAI FDE demo projects**](../README.md) · run everything below from this folder (`cd invoice-agent`) · CI: [`.github/workflows/invoice-agent.yml`](../.github/workflows/invoice-agent.yml) · 14 tests + end-to-end MCP run, all offline, no API key needed

An agent that clears invoice exceptions the way an accounts-payable analyst would: it pulls the
invoice, purchase order and goods receipt from an ERP **over MCP**, runs a three-way match,
investigates mismatches, has its proposal checked by code, then either posts automatically
or **pauses for human approval**, resumable hours later.

**Concepts you practice:** agentic workflow vs agent, LangGraph orchestration, MCP server and
client, tool design, human-in-the-loop interrupts, durable checkpoints, autonomy levels,
harness engineering (allowlist, budgets, audit log, AGENTS.md), loop engineering (independent
verifier, retries, stop rules), defense in depth on write tools.

```
fetch ─► duplicate? ─► reject        no PO? ─► escalate (ticket)
  └► three-way match ─┬─ clean ───────────────────────────────┐
                      └─ exception ─► investigate (LLM) ⇄ verify (code, max 3 tries)
                                                              ▼
                                   autonomy: L4 auto-post ≤ $5,000 clean │ L3 human approval
                                                              ▼
                                              post_invoice (MCP)  /  reject → ticket
```

## Frameworks and technologies

Versions are the ones locked in `uv.lock` (December 2026).

| Layer | Technology | Used for |
|---|---|---|
| Runtime and tooling | **Python 3.14** · **uv 0.14** · **ruff 0.17** | isolated, reproducible environment |
| Agent orchestration | **LangGraph 1.3** (`StateGraph`, `interrupt`, `Command`) | fetch → match → investigate → verify → autonomy → approval → post |
| Durable state | **langgraph-checkpoint-sqlite 3.2** (`AsyncSqliteSaver`) | paused approvals survive restarts |
| Tool protocol | **MCP Python SDK 2.4** (`MCPServer`, stdio client) | fake ERP exposed as an MCP server |
| Harness | `harness.yaml` allowlist, budgets, autonomy levels, audit log | blocks tools not on the list |
| Model (optional) | **Anthropic SDK 2.25** / **OpenAI SDK 3.76**; deterministic mock offline | proposes resolutions; verifier loop checks them |
| Evaluation | **pytest 9.2** + **AnyIO 4.16** | async graph and MCP tests |
| CI | **GitHub Actions** + `astral-sh/setup-uv` | lint, tests, CLI end-to-end |

## Run it (no API key needed)

```bash
uv sync                     # own .venv, Python 3.14, locked deps
uv run python -m invoice_agent.run reset
uv run python -m invoice_agent.run process            # 5 sample invoices
uv run python -m invoice_agent.run pending            # what is waiting for a human
uv run python -m invoice_agent.run approve INV-1002 --by jane
uv run python -m invoice_agent.run reject  INV-1003 --by jane --comment "dispute 2 missing laptops"
uv run python -m invoice_agent.run ledger             # what was actually paid, and tickets
uv run python -m invoice_agent.run blocked-demo       # harness refuses a tool not on the allowlist
MOCK_LLM_FLAKY=1 uv run python -m invoice_agent.run process INV-1003   # watch the verifier loop fix a wrong proposal
uv run pytest -q                                      # 14 tests (incl. data-integrity checks)
```

Set `ANTHROPIC_API_KEY` (or `OPENAI_API_KEY`) to run the investigate step on a real model.

### The five sample invoices

| Invoice | Situation | Expected outcome |
|---|---|---|
| INV-1001 | Clean match, $1,050 | Posted automatically (autonomy level 4) |
| INV-1002 | Price $110 vs PO $100; contract uplift effective Oct 2026 | Proposes PO update, pauses for approval ($5,500) |
| INV-1003 | 10 laptops invoiced, 8 received | Proposes short-pay $9,600, pauses for approval |
| INV-1004 | No purchase order | Escalated to AP team (ticket) |
| INV-1005 | Same vendor invoice number as INV-1001 | Rejected as duplicate |

### Use the ERP MCP server from other tools

`invoice_agent/erp_server.py` is a standard MCP server. Point any MCP client at it, for example in
a Claude Desktop or Claude Code MCP config:

```json
{ "mcpServers": { "acme-erp": { "command": "python", "args": ["/path/to/invoice_agent/erp_server.py"] } } }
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
| `invoice_agent/erp_server.py` | MCP server: 8 tools incl. a dangerous one the harness blocks; server-side approval limit |
| `invoice_agent/graph.py` | LangGraph state machine: nodes, conditional edges, `interrupt()` for approval |
| `invoice_agent/matching.py` | Three-way match and the proposal verifier (all money math is code) |
| `invoice_agent/harness.py` + `harness.yaml` | Tool allowlist, call budget, audit log |
| `invoice_agent/prompts.py` | System prompt and investigation prompt with verifier feedback |
| `invoice_agent/llm.py` | Claude / OpenAI / deterministic mock (with a "flaky" mode) |
| `invoice_agent/run.py` | CLI; checkpoints in `.erp_state/checkpoints.db` |
| `AGENTS.md` | Rules for coding agents and engineers working on the repo |
| `tests/test_claude_adapter.py` | The Claude adapter against a fake SDK: room for thinking, text read by block type, truncated replies refused |

## Exercises

1. Add a "vendor not approved" rule: never post, always escalate. Write the test first.
2. Lower `auto_post_limit` to 1,000 in `harness.yaml` and see which runs change level.
3. Add an approval expiry: if nobody approves within 48 hours, escalate.
4. Swap the MockLLM for Claude and compare its rationales with the verifier's checks.
5. Expose the agent itself as an MCP tool or an A2A agent so another agent can submit invoices.
