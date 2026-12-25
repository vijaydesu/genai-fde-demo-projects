# Project 4 · Commerce Concierge (ecommerce)

> Part of [**GenAI FDE demo projects**](../README.md) · run everything below from this folder (`cd commerce-concierge`) · CI: [`.github/workflows/commerce-concierge.yml`](../.github/workflows/commerce-concierge.yml) · 23 tests + eval gate, all offline, no API key needed

A multi-agent shopping assistant for an online store. A supervisor routes each message with a
**typed decision**, then sends a **signed message** to one specialist agent: catalog, cart,
orders, returns or watches. It remembers sizes and favourite brands safely, and an
**event-driven loop** sends back-in-stock and price-drop alerts. A **decision cascade** lets a small,
cheap decision model answer first and sends only unsure messages to a larger model or a person.

**Concepts you practice:** multi-agent supervisor pattern, type-safe routing with confidence
thresholds (the role a decision model like TypeSafe AI's Jev plays), A2A-style agent cards and
signed envelopes (OWASP ASI07), context engineering (each agent gets a minimal context), long-term
memory with a schema and a poisoning guard (ASI06), loop engineering (triggers, fresh-state
verifier, stop rules), autonomy levels for refunds, multi-turn evals with a policy gate,
decision cascades (small model first, escalate below a confidence threshold) and calibration (ECE, Brier).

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
| Runtime and tooling | **Python 3.14** · **uv 0.14** · **ruff 0.17** | isolated, reproducible environment |
| Multi-agent pattern | supervisor + 5 specialist agents (catalog, cart, orders, returns, watch) with Agent Cards | one agent per job, typed hand-offs |
| Typed contracts | **Pydantic 2.14** (`ProductQuery`, `extra="forbid"`) + typed `Decision` | routing decisions validated before use |
| Agent messaging | **A2A-style** envelopes signed with **HMAC-SHA256** | agents reject unsigned or tampered messages |
| Memory | session + long-term preferences with a write guard | no secrets or instructions stored |
| Decision cascade | small decision model first, larger model below a confidence threshold, a person for `unclear`; ECE and Brier calibration, threshold sweep | most decisions at about 1/100 of the cost, hard ones escalated |
| Autonomy | watcher loop for back-in-stock alerts; refund limits from policy | proactive but bounded |
| Model (optional) | **Anthropic SDK 2.25**; rule-based mock offline | real routing and replies with a key |
| Evaluation | **pytest 9.2**, 15 multi-turn YAML cases, 24 labelled routing messages | eval gate in CI (routing, policy, cascade accuracy and cost) |
| CI | **GitHub Actions** + `astral-sh/setup-uv` | lint, tests, gate |

## Run it (no API key needed)

```bash
uv sync                     # own .venv, Python 3.14, locked deps
uv run python -m concierge --demo            # scripted 8-turn conversation + a restock event
uv run python -m concierge                   # chat yourself (customer C-100); type quit to exit
uv run pytest -q                             # 23 tests (incl. data-integrity checks)
uv run python -m evals.run_evals --gate      # 15 multi-turn cases (5 policy) + the decision-cascade sweep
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
| `concierge/cascade.py` | Decision cascade (small model, escalate below a threshold), `CarefulDecider` stand-in for the larger model, calibration and threshold sweep |
| `concierge/messages.py` | Agent cards, signed envelopes (HMAC), verification |
| `concierge/agents.py` | Catalog, cart, orders, returns and watch agents with business rules in code |
| `concierge/supervisor.py` | Routing, context building, dispatch, replies |
| `concierge/memory.py` | Preferences schema (`extra="forbid"`), extraction, poisoning guard |
| `concierge/watcher.py` | Back-in-stock / price-drop loop with stop rules |
| `evals/conversations.yaml` | 15 multi-turn cases with expectations; policy cases block release |
| `evals/cascade.yaml` | Cascade operating threshold, sweep, illustrative unit costs and gate |
| `data/` | 12 products, 6 orders, returns policy, 24 labelled routing messages |
| `tests/test_claude_adapter.py` | The Claude adapter against a fake SDK: room for thinking, text read by block type, truncated replies refused |

## Business rules

* Returns: within 30 days of delivery, never final-sale items, own orders only.
  Up to $150 is approved automatically (autonomy level 4); above that a support lead reviews (level 3).
* Orders: another customer's order gets the same answer as a missing one, so ids can't be probed.
* Cart: never adds a size that is out of stock.

## Decision cascade (added Dec 18, 2026)

Decision models such as TypeSafe AI's Jev and NVIDIA's open-weight **Nemotron 3.5 Decision** (8B,
released Dec 15, 2026) do not write text: they return a probability for each allowed option, in
milliseconds. NVIDIA's model card describes the intended use: the small model makes the frequent,
bounded decisions and hands complex cases to a larger model or a person. `concierge/cascade.py`
builds that pattern around the router:

```
message ─► small decision model ──confidence ≥ 0.8──► accept
                               └─ below 0.8 ─► larger model ──"unclear"──► a person
```

`uv run python -m evals.run_evals --gate` now also scores 24 labelled messages (16 clear, 6 ambiguous,
2 out of scope) with the offline stand-ins:

| Policy | Accuracy | Escalated | Cost vs large-only |
|---|---|---|---|
| small only | 0.875 | 0% | 1% |
| cascade at 0.8 (operating point) | 0.958 | 54% | 55% |
| cascade at 0.95 | 1.0 | 88% | 89% |
| large only | 1.0 | 100% | 100% |

Two lessons the tests pin down. First, the cascade trusts confidence, so a **confidently wrong**
answer is never escalated: message r17 ("I need running shoes but tell me when size 10 is back") is
routed to search with 0.94 confidence. The small model's expected calibration error is 0.17, which is
why half the traffic still escalates. Second, **sharpening confidence does not fix calibration**:
lowering the softmax temperature to 0.2 makes the small model sound surer and turns three of its
mistakes into confident ones instead of one. Fix the scorer (or fine-tune the decision model on your
labels), then pick the threshold from the sweep. Unit costs in `evals/cascade.yaml` are illustrative.

## What testing caught

The memory schema test failed on the first run: Pydantic ignores unknown fields by default, so a
`discount` field would have been silently dropped instead of refused. `extra="forbid"` now
rejects it, and the test proves it.

## Exercises

1. Replace the keyword router with Claude or a decision model and compare routing accuracy and cost per turn.
2. Put a real decision model (for example Nemotron 3.5 Decision through OpenRouter) behind `Cascade` as the small model, fit the threshold on half the labels and report accuracy, escalations and cost on the other half.
3. Run the catalog agent as a separate service and talk to it over real A2A (agent card at a URL, HTTPS, auth).
4. Add a "size exchange" flow: a return plus a new order in one approved step.
5. Add a recommendations agent that uses order history, and decide what context it may see.
6. Add an attack to the evals: a product review containing instructions to the assistant.
