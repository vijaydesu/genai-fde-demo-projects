# Project 4 · Commerce Concierge (ecommerce)

> Part of [**GenAI FDE demo projects**](../README.md) · run everything below from this folder (`cd commerce-concierge`) · CI: [`.github/workflows/commerce-concierge.yml`](../.github/workflows/commerce-concierge.yml) · 12 tests + eval gate, all offline, no API key needed

A multi-agent shopping assistant for an online store. A supervisor routes each message with a
**typed decision**, then sends a **signed message** to one specialist agent: catalog, cart,
orders, returns or watches. It remembers sizes and favourite brands safely, and an
**event-driven loop** sends back-in-stock and price-drop alerts.

**Concepts you practice:** multi-agent supervisor pattern, type-safe routing with confidence
thresholds (the role a decision model like TypeSafe AI's Jev plays), A2A-style agent cards and
signed envelopes (OWASP ASI07), context engineering (each agent gets a minimal context), long-term
memory with a schema and a poisoning guard (ASI06), loop engineering (triggers, fresh-state
verifier, stop rules), autonomy levels for refunds, multi-turn evals with a policy gate.

```
message ─► memory extract (schema + guard)
        ─► typed router: route + confidence ──(< 0.45)──► clarifying question
        ─► supervisor builds a minimal context ─► signed envelope ─► specialist agent
              catalog · cart · orders · returns · watches     (each verifies signature + skill)
inventory / price events ─► watcher loop ─► verify on fresh state ─► notify once (≤3/day, 30-day TTL)
```

## Frameworks and technologies

Versions are the ones locked in `uv.lock` (December 2026).

| Layer | Technology | Used for |
|---|---|---|
| Runtime and tooling | **Python 3.14** · **uv 0.13** · **ruff 0.17** | isolated, reproducible environment |
| Multi-agent pattern | supervisor + 5 specialist agents (catalog, cart, orders, returns, watch) with Agent Cards | one agent per job, typed hand-offs |
| Typed contracts | **Pydantic 2.14** (`ProductQuery`, `extra="forbid"`) + typed `Decision` | routing decisions validated before use |
| Agent messaging | **A2A-style** envelopes signed with **HMAC-SHA256** | agents reject unsigned or tampered messages |
| Memory | session + long-term preferences with a write guard | no secrets or instructions stored |
| Autonomy | watcher loop for back-in-stock alerts; refund limits from policy | proactive but bounded |
| Model (optional) | **Anthropic SDK 2.20**; rule-based mock offline | real routing and replies with a key |
| Evaluation | **pytest 9.2**, 15 multi-turn YAML cases | eval gate in CI |
| CI | **GitHub Actions** + `astral-sh/setup-uv` | lint, tests, gate |

## Run it (no API key needed)

```bash
uv sync                     # own .venv, Python 3.14, locked deps
uv run python -m concierge --demo            # scripted 8-turn conversation + a restock event
uv run python -m concierge                   # chat yourself (customer C-100); type quit to exit
uv run pytest -q                             # 12 tests (incl. data-integrity checks)
uv run python -m evals.run_evals --gate      # 15 multi-turn cases, 5 of them policy cases
```

Set `ANTHROPIC_API_KEY` to route and extract queries with Claude; outputs are validated against
the same typed schema, and invalid output falls back to a clarifying question.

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
| `concierge/decisions.py` | Typed router (`Decision` with confidence) and `ProductQuery` extraction; mock and Claude versions |
| `concierge/messages.py` | Agent cards, signed envelopes (HMAC), verification |
| `concierge/agents.py` | Catalog, cart, orders, returns and watch agents with business rules in code |
| `concierge/supervisor.py` | Routing, context building, dispatch, replies |
| `concierge/memory.py` | Preferences schema (`extra="forbid"`), extraction, poisoning guard |
| `concierge/watcher.py` | Back-in-stock / price-drop loop with stop rules |
| `evals/conversations.yaml` | 15 multi-turn cases with expectations; policy cases block release |
| `data/` | 12 products, 6 orders, returns policy |

## Business rules

* Returns: within 30 days of delivery, never final-sale items, own orders only.
  Up to $150 is approved automatically (autonomy level 4); above that a support lead reviews (level 3).
* Orders: another customer's order gets the same answer as a missing one, so ids can't be probed.
* Cart: never adds a size that is out of stock.

## What testing caught

The memory schema test failed on the first run: Pydantic ignores unknown fields by default, so a
`discount` field would have been silently dropped instead of refused. `extra="forbid"` now
rejects it, and the test proves it.

## Exercises

1. Replace the keyword router with Claude or a decision model and compare routing accuracy and cost per turn.
2. Run the catalog agent as a separate service and talk to it over real A2A (agent card at a URL, HTTPS, auth).
3. Add a "size exchange" flow: a return plus a new order in one approved step.
4. Add a recommendations agent that uses order history, and decide what context it may see.
5. Add an attack to the evals: a product review containing instructions to the assistant.
