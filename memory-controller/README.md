# Project 7 · Memory Controller (learned agent memory)

> Part of [**GenAI FDE demo projects**](../README.md) · run everything below from this folder (`cd memory-controller`) · CI: [`.github/workflows/memory-controller.yml`](../.github/workflows/memory-controller.yml) · 32 tests + eval gate, all offline, no API key needed

An agent with memory has to decide, before every model call, what memory to use: look something
up, look it up with a reworded query, reuse a run that already solved this kind of task, clean up
conflicting entries first, or skip memory entirely. Most agents do the same thing every time
(retrieve the top 3). This project learns the choice instead.

A small controller looks at a few cheap features of the task and the memory store, picks one of
five memory operations, and updates a score table from how the task turned out. No extra model
calls, no change to the model or the store. It rebuilds, at a size you can read line by line, the
idea of MEMCON (*Memory as a Controlled Process*, arXiv 2607.13591, covered in The Batch on
20 Nov 2026), which reported up to 15.2 points better task success and 5–20% fewer tokens across six
benchmarks by learning when to retrieve, re-query, reuse, merge, forget or skip.

**New (Dec 13, 2026): evidence-linked memory.** `memctl/evidence.py` adds the idea of WikiTrace
(arXiv 2611.14320, The Batch, 11 Dec 2026): every one-line insight links to the run it came from and
to the trace spans behind it, and the agent reads that evidence whenever an insight looks doubtful.
The evals report **gain and regression separately**, because an average hides the tasks memory broke.

**New (Jan 1, 2027): retest before credit.** `memctl/fixes.py` adds the per-task credit rule of EviMap
(arXiv 2612.48915, 30 Dec 2026): an edit to the agent is remembered as a fix only if the old version
fails every retry and the edit passes twice. One success after an edit may just be luck.

> t18 "Which VPN gateway host should remote staff use now?"
> → fixed top-3 retrieval returns **two** VPN memories (vpn1, and vpn2 from yesterday's change
> notice); the agent cannot tell which is current and fails.
> → the controller sees `conflict` in its probe, runs **merge** (keep the newest version of each
> key), then retrieves: **vpn2.northwind.example**.

## Frameworks and technologies

Versions are the ones locked in `uv.lock` (January 2027).

| Layer | Technology | Used for |
|---|---|---|
| Runtime and tooling | **Python 3.14** · **uv 0.14** · **ruff 0.17** | isolated, reproducible environment |
| Memory store | **SQLite** (standard library) | facts with keys and versions, successful runs; `merge`, `forget` |
| Retrieval | **bm25s 0.3** over memory texts (needs NumPy 2.6) | the `retrieve` and `requery` operations and the state probe |
| Query rewriting | glossary in `data/glossary.yaml` | the `requery` operation (stand-in for a small rewrite model) |
| Controller | **UCB1 contextual bandit** in plain Python | score table per state and action |
| Typed contracts | **Pydantic 2.14** (`Task`, `Write`) | workload schema with `extra="forbid"` |
| Evidence-linked memory | **SQLite** insights → compilations → spans, three plain-Python checks | `memctl/evidence.py`: conflict, failed-run origin, missing detail; descend to evidence |
| Fix credit | plain Python, Jeffreys prior, seeded simulation | `memctl/fixes.py`: credit a fix only after both versions are rerun |
| Model (optional) | **Claude via Anthropic SDK 2.25** (`ClaudeAgent`) | does the tasks for real when `ANTHROPIC_API_KEY` is set |
| Evaluation | **pytest 9.2**, YAML thresholds | 32 tests, three-policy comparison, gain/regression report, fix-credit comparison, release gate |
| CI | **GitHub Actions** + `astral-sh/setup-uv` | lint, tests, gate, JSON report |

## Topics covered

* **Agent memory as a policy**, not a fixed pipeline step
* **Five memory operations**: skip, retrieve, re-query, reuse a successful run, merge conflicting entries
* **State features from a cheap probe**: does the question match memory directly, only after rewriting, or not at all; do the matches conflict; is there a stored run of the same task template
* **Contextual bandits and UCB exploration**, and what the exploration costs on rare states
* **Reward design**: success minus the extra tokens the memory choice added, so long and short tasks share one scale
* **Stale and conflicting memory**: why an update without a merge makes an agent worse
* **Evals for memory**: success rate, tokens per task and cost per solved task, against two baselines
* **Evidence-linked memory**: insights that point to their run and trace spans; three cheap checks decide when to read the evidence
* **Gain and regression**: which tasks memory fixed and which it broke, reported separately
* **Credit assignment**: telling a real fix from a lucky retry before it becomes a lesson, and what the extra runs cost

## Run it (no API key needed)

```bash
uv sync                                               # own .venv, Python 3.14, locked deps
uv run python -m memctl.run                           # controller, 6 passes, mock agent
uv run python -m memctl.run --policy fixed-top3 --passes 1
uv run python -m memctl.run --trace runs/trace.jsonl --table   # every decision as JSONL + the learned score table
uv run python -m memctl.evidence                      # evidence-linked memory: none vs insights only vs trace-linked
uv run python -m memctl.fixes                         # did the edit fix it, or was it luck?
uv run pytest -q                                      # 32 tests (incl. data-integrity checks)
uv run python -m evals.run_evals --gate               # all three comparisons + release gate
```

Result with the offline agent (last pass for the controller):

| Policy | Task success | Input tokens / task | Memory tokens / pass | Cost per solved task |
|---|---|---|---|---|
| No memory | 50.0% | 368 | 0 | $0.00294 |
| Fixed top-3 retrieval | 84.4% | 387 | 624 | $0.00183 |
| **Learned controller** | **100%** | **354** | 450 | **$0.00142** |

Learning curve: the controller scores 75% on its first pass while it tries every operation,
93.8% on passes 2–4, and 100% from pass 5. The two tasks it keeps failing until then (t18, t25) are
the only ones in their states, asked once per pass right after an update, so it needs a pass per
operation to find that merge is the answer. That is the real cost of exploration on rare states,
and why exercise 2 seeds the table.

Learned choices: nothing related in memory → **skip**; direct match → **retrieve**; match only
after rewording → **requery**; conflicting matches → **merge**; a stored run of the same task
template → **reuse** (one step instead of three).

The agent (`memctl/agent.py`) is a deterministic stand-in for an LLM with the behaviors that matter
here: it needs each fact in context with exactly one current value, stops when two memories
disagree, and finishes a repeat task in one step from a reused run. Every step re-sends the prompt
plus the memory in context, so tokens add up per step. Everything else (SQLite store, BM25,
probe, controller, traces, evals) runs for real. The numbers show the mechanism on a built
workload, not a benchmark result; run it with Claude before you quote a gain.

## Evidence-linked memory (trace-linked insights)

A memory that stores only lessons ("roll back search to v41") can make an agent worse: the lesson
may come from a run that failed, two lessons may disagree, or the lesson may leave out the detail
needed to act on it. Here memory has three layers in SQLite, and every insight must link to a stored
run and to spans of that run, or the store rejects it:

```
insight  "Fail over the orders database with failover_db to orders-replica-1."   run=r08b  spans=[r08b.s1]
   └─ compilation r08b (failed): tried orders-replica-1, which was 40 minutes behind; failover aborted.
         └─ span r08b.s1  failover_db(cluster=orders, target=orders-replica-1) -> aborted: replica lag 2,400 s
```

Before each of 12 ops tasks the agent retrieves the insights for that task (BM25, kept to the task
template) and runs three checks with no model call: **conflict** (two insights disagree),
**failed origin** (learned from a failed run) and **missing detail** (the tool needs an argument the
insight leaves out, per `data/tools.yaml`). If all pass it uses the insight; if any fails it reads the
linked compilations and spans and acts on the newest action that worked, or falls back to its own
default if every linked run failed.

| Policy | Success | Gain | Regression | Input tokens / task | Cost per solved task |
|---|---|---|---|---|---|
| No memory | 33.3% | – | – | 280 | $0.00336 |
| Insights only (trust the newest) | 41.7% | 25.0% | **16.7%** (o06, o07) | 295 | $0.00283 |
| **Trace-linked** | **91.7%** | 58.3% | **0%** | 319 | **$0.00139** |

Insights alone fix three tasks and break two that the agent solved with no memory, both from lessons
learned on failed runs. Trace-linked memory reads the evidence on the seven doubtful tasks, costs 24
more input tokens per task on average, and breaks nothing. Task o12 stays unsolved on purpose: its only
lesson came from a failed run, so the evidence says what not to do but not what to do.

The insights in `data/insights.jsonl` stand in for a writer step; exercise 6 has Claude Haiku 5.5
write them from the traces instead.

## Retest before credit (is the fix real?)

An agent fails a task, you edit its prompt or a tool, and the next run passes. Would the old version have
passed on a second try? The EviMap authors retested 63 such apparent fixes on OfficeQA. In the 23 where every
earlier attempt had failed, the **old** version still passed 31.9% of new runs on average, against 50.0% with the
edit. Memory that records "this edit works" after one success therefore stores some luck as lessons.

`judge(policy, old, new)` takes two functions that each run one version of your agent once:

| Policy | What it asks | False credit | Real fixes found | Partial gains found | Agent runs per fix |
|---|---|---|---|---|---|
| First success | did one run pass after the edit? | 21.3% | 100% | 100% | 2 |
| **Confirmed** (EviMap's per-task rule) | did the old version fail 3 of 3, and the edit pass 2 of 2? | **3.7%** | 81.8% | 31.4% | 4.4 |
| Head-to-head | over 6 new runs each, does the edit pass at least 3 more? | 1.3% | 98.4% | 46.9% | 14 |

"False credit" is the share of credited edits that did nothing or did harm. The strict rule has a price: it misses
most partial gains, such as a task that went from 35% to 75%, because the old version sometimes passes. So
`unconfirmed` means "not shown", never "useless". The paper handles this by scoring an edit's overall gain across many
tasks separately from individual fixes; `expected_pass_rate` is the baseline it uses (0 passes in 2 runs counts as
1/6, not 0).

These are seeded simulations of 24 invented edits with known pass rates, 500 trials each. The percentages depend on
that mix (8 real, 4 partial, 8 lucky, 4 harmful), so read them as the trade-off, not as rates to expect from
your agent.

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
export LLM_MODEL=claude-sonnet-5-6   # optional
uv sync --extra llm
uv run python -m memctl.run --agent claude --passes 3 --trace runs/claude.jsonl
```

Claude does one model call per task here (no multi-step tool loop), and success means its answer
names the current value of every fact the task needs. Compare its trace with the mock's.

## Test data

All data ships in `data/` and is described in [`data/README.md`](data/README.md). `tests/test_data.py` fails the build if the workload loses a property the evals rely on.

## Layout

| Path | What it does |
|---|---|
| `data/tasks.jsonl` | 32 helpdesk tasks: teach, update, simple, recall, paraphrase, procedure, repeat |
| `data/glossary.yaml` | Query rewrites for the `requery` operation |
| `memctl/store.py` | SQLite memory store: versioned facts, runs, BM25 search, `merge`, `forget` |
| `memctl/features.py` | The probe: overlap (raw, expanded, none), conflict, similar run |
| `memctl/controller.py` | `NoMemory`, `FixedTopK` and the `UCBController` score table |
| `memctl/runner.py` | probe → choose → memory operation → agent → reward → write; JSONL traces |
| `memctl/agent.py` | Deterministic agent and token accounting |
| `memctl/llm.py` | `ClaudeAgent`: Claude does the tasks with the same memory context |
| `memctl/run.py` | CLI |
| `memctl/evidence.py` | Evidence-linked memory: three-layer store, checks, descent, three-policy comparison with gain and regression |
| `memctl/fixes.py`, `data/harness_fixes.jsonl` | Retest before credit: three policies over 24 simulated harness edits with known pass rates |
| `data/ops_tasks.jsonl`, `data/insights.jsonl`, `data/trace_runs.jsonl`, `data/tools.yaml` | 12 ops tasks, 12 linked insights, 12 past runs with spans, tool argument catalog |
| `evals/run_evals.py` | All three comparisons and the release gate; `evals/thresholds.yaml` |
| `tests/test_claude_adapter.py` | The Claude adapter against a fake SDK: room for thinking, text read by block type, truncated replies refused |

## Exercises

1. Add a **forget** operation that drops the lowest-value memory when the store passes a size limit, and a size feature to the state. Does the controller learn when to use it?
2. Seed the score table with sensible priors (merge on conflict, reuse on a similar run). How many passes does it now need to reach 100%?
3. Replace the glossary with a small model that rewrites the question, and count its tokens in `OP_TOKENS["requery"]`.
4. Run `--agent claude` for three passes and compare cost per solved task with fixed top-3.
5. Plug the controller into Project 4's Commerce Concierge memory, or into the Harness Lab plan in Part 3, and log its choice in every trace.
6. Replace `data/insights.jsonl` with a writer: after each run, have Claude Haiku 5.5 compile the trace and propose up to three insights with structured output, each citing span ids. Does the store's link check reject any?
7. Make trace-linked memory the controller's `retrieve` action, so the score table also learns when reading evidence is worth its tokens.
8. Edit one prompt in Project 4 or 8, then pass two real runners to `judge("confirmed", old, new)`. Write an insight only when it returns credit, and log the unconfirmed ones with their run counts.
