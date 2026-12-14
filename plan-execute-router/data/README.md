# Test data · Plan–Execute Router

| File | Contents | Used by |
|---|---|---|
| `tasks.jsonl` | 12 coding tasks, 40 steps, for a fictional orders and billing codebase | every policy, every test |
| `approvals.yaml` | Approval tier per tool: `auto`, `ask` (open a PR, deploy), `deny` | the router before each step |
| `prices.yaml` | Illustrative prices and speeds for the strong and cheap tiers | cost and latency in the evals |
| `../evals/thresholds.yaml` | Release gate | `evals/run_evals.py` |

Each step can carry a `trap`, which only the simulated environment reads:

| Trap | Steps | What happens on the cheap executor | What the planner does |
|---|---|---|---|
| `hard` | 7 | its check fails twice | splits the step (4 are `splittable`) or gives it to the strong model (3) |
| `surprise` | 4 | the tool returns an unexpected shape; it hands back | adds an adapter step |
| `choice` | 3 | an open design choice; it hands back with the options | settles it from the project's conventions (`answer`) |
| `flaky` | 2 | the check fails once, passes on retry | nothing: a retry is noise, not a hand-back |

Tasks t01–t04 have no real trap, so the cheap model alone solves exactly those four. t12 holds four
traps, one more than the hand-back cap, so the router must stop it and say why.

All names and values are invented. `tests/test_data.py` checks these counts, that every choice's
answer is one of its options, and that every task is a valid typed plan.
