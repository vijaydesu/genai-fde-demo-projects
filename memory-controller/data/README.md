# Test data · Memory Controller

| File | Contents | Used by |
|---|---|---|
| `tasks.jsonl` | 32 tasks for a fictional *Northwind* platform team's helpdesk, in the order they arrive in one working week | every policy, every test |
| `glossary.yaml` | 17 query rewrites ("standby" → "replica", "blackout" → "freeze") | the `requery` operation and the probe |
| `../evals/thresholds.yaml` | Release gate and the actions the score table must settle on | `evals/run_evals.py` |
| `ops_tasks.jsonl` | 12 ops tasks for the evidence-linked memory comparison, each with the agent's no-memory default action and the solving action | `memctl/evidence.py` |
| `trace_runs.jsonl` | 12 past runs: a one-line compilation, passed or failed, and the raw spans (tool, args, result) | the evidence store |
| `insights.jsonl` | 12 one-line insights, each linked to a run and to span ids of that run | the evidence store |
| `harness_fixes.jsonl` | 24 invented edits to an agent, each with its true pass rate before and after: 8 real fixes, 4 partial gains, 8 that change nothing, 4 that do harm | `memctl/fixes.py` |
| `tools.yaml` | 12 ops tools and the arguments each needs | the missing-detail check |

Task kinds and why each is there:

| Kind | Count | What it tests | Best memory choice |
|---|---|---|---|
| `teach` | 8 | The agent observes a fact (it is written to memory after the task) | skip |
| `update` | 2 | A newer value for a fact already in memory (VPN gateway moved, log retention changed), which leaves two conflicting memories | skip or requery |
| `simple` | 6 | Writing tasks that need no memory | skip |
| `recall` | 6 | Needs one fact; the question uses the memory's own words | retrieve |
| `paraphrase` | 5 | Needs one fact; the question uses different words ("standby database" for "replica") | requery |
| `procedure` | 2 | A three-step task that needs two facts; a successful run is stored | retrieve |
| `repeat` | 3 | Same task template as an earlier procedure | reuse (one step) |

Two tasks are asked right after an update (t18 after t17, t25 after t24): those need **merge** first.

Ops task cases for the evidence-linked memory comparison:

| Case | Count | What it tests |
|---|---|---|
| `plain` | 3 | A complete insight from a passed run; the default action is wrong, so memory helps |
| `easy` | 2 | No insight for the template; the default action is right |
| `failed-origin` | 2 | The only insight came from a failed run; the default is right, so trusting the insight is a regression |
| `conflict` | 2 | Two insights disagree; the newer one came from a failed run |
| `vague` | 2 | The insight leaves out an argument; only the trace span has it |
| `unsolved` | 1 | The only insight came from a failed run and the default is wrong too; evidence shows what not to do, not what to do |

All names, hosts and values are invented. `tests/test_data.py` checks that every needed fact is
written before it is needed, that repeats follow a procedure with the same signature, that each task
kind lands in the probe state the evals expect, that every paraphrase really needs the glossary, and
that fixed top-3 retrieval fails exactly the paraphrase and conflict tasks.
