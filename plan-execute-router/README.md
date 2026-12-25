# Project 8 · Plan–Execute Router (planner and executor model routing)

> Part of [**GenAI FDE demo projects**](../README.md) · run everything below from this folder (`cd plan-execute-router`) · CI: [`.github/workflows/plan-execute-router.yml`](../.github/workflows/plan-execute-router.yml) · 18 tests + eval gate, all offline, no API key needed

Most steps in a coding task are easy: read a file, rename a key, run the tests. A few are hard, a
few return something unexpected, and a few hide a design choice. Running every step on the strongest
model wastes money; running them all on the cheapest one fails the task.

This project splits the work. A strong model writes a typed plan once. A cheap model carries it out
one step at a time, retrying once. Three hand-back rules send work back to the planner instead of
letting the cheap model guess: **a check failed twice**, **a tool returned something unexpected**,
or **a design choice is open**. The planner revises only the steps that are left, and a cap stops a
task that keeps handing back. It rebuilds, at a size you can read line by line, the Orchestrator idea
in Google Antigravity (one model plans, another executes; covered in The Batch on 27 Nov 2026 and
outlined in Part 3's archive for that week).

> t09 "Retry failed webhook deliveries"
> → the cheap executor gets `{'data': [...], 'next': ...}` instead of a list and **hands back**; the
> planner adds an adapter step.
> → the next step needs a retry policy: the executor **hands back** the two options; the planner
> settles *backoff + DLQ*.
> → tests pass, and deploying to staging still waits for a human approval.

## Frameworks and technologies

Versions are the ones locked in `uv.lock` (December 2026).

| Layer | Technology | Used for |
|---|---|---|
| Runtime and tooling | **Python 3.14** · **uv 0.14** · **ruff 0.17** | isolated, reproducible environment |
| Typed plans | **Pydantic 2.14** (`Plan`, `PlanStep`, `HandBack`) | planner–executor contract; closed tool set, `extra="forbid"` |
| Routing loop | plain Python (`pxrouter/router.py`, about 80 lines) | attempts, hand-backs, cap, three policies |
| Approvals | **PyYAML 6** policy file (`data/approvals.yaml`) | `ask` tier for pull requests and deploys, whatever model runs the step |
| Tracing | **OpenTelemetry SDK 1.46** + JSONL | one span per model call, approval, hand-back and stop |
| Model (optional) | **Claude via Anthropic SDK 2.25** (`ClaudePlanner`) | Claude writes and revises the typed plan |
| Evaluation | **pytest 9.2**, YAML thresholds | 18 tests, three-policy comparison, release gate |
| CI | **GitHub Actions** + `astral-sh/setup-uv` | lint, tests, gate, JSON report |

No agent framework: the loop is short enough that every hand-back can be explained in an interview.

## Topics covered

* **Planner and executor routing**: what a strong model is worth paying for, and what it isn't
* **Typed plans** as the contract between two models; refusing a bad plan at the boundary
* **Hand-back rules** instead of guessing: check failed twice, unexpected tool result, open design choice
* **Retries vs hand-backs**: a flaky check is noise; a second failure is a signal
* **Caps and stop reasons**: a loop that cannot finish should stop and name why
* **Approvals that don't depend on the model**: routing never lowers a step's approval tier
* **Cost per solved task and latency** against two single-model baselines

## Run it (no API key needed)

```bash
uv sync                                          # own .venv, Python 3.14, locked deps
uv run python -m pxrouter.run --explain t09      # every call and hand-back for one task
uv run python -m pxrouter.run --explain t12      # four hand-backs needed, three allowed: the run stops
uv run python -m pxrouter.run --policy cheap-only --explain t09
uv run python -m pxrouter.run --trace runs/trace.jsonl
uv run pytest -q                                 # 18 tests (incl. data-integrity checks)
uv run python -m evals.run_evals --gate          # three-policy comparison + release gate
```

Result with the offline models (illustrative prices: $5 / $25 and $1 / $5 per million tokens):

| Policy | Solved | Cost per solved task | Seconds per task | Tokens on the cheap model |
|---|---|---|---|---|
| Strong model only | 12 / 12 | $0.113 | 31.1 | 0% |
| Cheap model only | 4 / 12 | $0.046 | 7.0 | 100% |
| **Router** | **11 / 12** | **$0.073** | **23.7** | **78.6%** |

The router costs 64% of strong-only per solved task and takes 76% of the time. 27 of its 91 calls
go to the strong model: 12 plans, 13 revisions and 2 unsplittable hard steps. It fails only t12,
which needs four hand-backs; with `--cap 4` it passes.

The executor and checks are a deterministic simulation (`pxrouter/env.py`) with the behaviors
that matter for routing. Everything else (typed plans, the loop, approvals, traces, evals) runs
for real. Read the numbers for the mechanism, not the size of the gain.

## What testing caught

The first token model gave each executor call a short prompt (about 1,100 input tokens). With
that, the router was only 16% cheaper per solved task than strong-only, because planning and
revisions, which always run on the strong model, were a large share of the bill. Real coding steps
re-send files, diffs and test output, so the model now uses about 2,750 to 3,800 input tokens per
execution call, and the router comes in 36% cheaper. The lesson: routing saves money in proportion
to how much of a task's tokens are execution. Measure that share on your own traces before
promising a number.

## Environment (uv)

Each project is its own uv project with its own virtual environment (`.venv/`), pinned Python
(`.python-version` → 3.14) and a lockfile (`uv.lock`), so projects never share or fight over packages.

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh   # once; or: brew install uv / pipx install uv
uv sync                                          # creates .venv, installs Python 3.14 if missing, installs locked deps + dev group
uv sync --extra llm                              # add the Anthropic SDK (only needed with an API key)
uv run ruff check .                              # lint
uv lock --upgrade && uv sync                     # move every dependency to its newest release
```

## Use a real model

```bash
export ANTHROPIC_API_KEY=...
export PLANNER_MODEL=claude-opus-5-6   # optional
uv sync --extra llm
uv run python -m pxrouter.run --planner claude --explain t09
```

Claude writes and revises the plan; the executor and checks stay simulated. To route real
execution, run the executor on `claude-haiku-5-5` inside your own harness with real tests as the
checks, and keep the same hand-back rules.

## Test data

All data ships in `data/` and is described in [`data/README.md`](data/README.md). `tests/test_data.py` fails the build if the workload loses a property the evals rely on.

## Layout

| Path | What it does |
|---|---|
| `data/tasks.jsonl` | 12 tasks, 40 steps, with hard steps, surprises, open choices and flaky checks |
| `data/approvals.yaml` | Approval tier per tool |
| `data/prices.yaml` | Prices and speeds of the two tiers |
| `pxrouter/plan.py` | `Plan`, `PlanStep`, `HandBack`: the typed contract |
| `pxrouter/planner.py` | `OfflinePlanner`: plan once, revise the remaining steps |
| `pxrouter/env.py` | Simulated repository: runs a step on a tier and reports the check |
| `pxrouter/router.py` | The loop, the three policies, the cap, summaries |
| `pxrouter/approvals.py` | Approval tiers from the policy file |
| `pxrouter/trace.py` | OpenTelemetry spans and JSONL events |
| `pxrouter/llm.py` | `ClaudePlanner`: Claude returns the same typed objects |
| `pxrouter/run.py` | CLI |
| `evals/run_evals.py` | Three-policy comparison and release gate; `evals/thresholds.yaml` |
| `tests/test_claude_adapter.py` | The Claude adapter against a fake SDK: room for thinking, text read by block type, truncated replies refused |

## Exercises

1. Raise the cap to four. t12 passes; what happens to cost and seconds per task?
2. Add a policy that escalates the whole task to the strong model on its first hand-back, and compare.
3. Give `env.py` a tier between the two (a mid-price model) and route hard steps there before the strong model.
4. Run the executor on Claude Haiku 5.5 in your own harness with real tests as the checks, and keep these evals.
5. Send the JSONL trace to Langfuse, cluster the hand-backs by reason, and turn the biggest cluster into a new task.
