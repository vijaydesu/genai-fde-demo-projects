# Test data · Policy Copilot

Everything the app, tests and evals need ships in this repo. No downloads, no external services.

| File | Contents | Used by |
|---|---|---|
| `policies/pto-policy.md` | PTO accrual, carryover, requests, sick leave · access `all` | golden q01 |
| `policies/travel-expense.md` | flights, hotel caps, per diem, receipts · `all` | q02, q03, q04, q16 |
| `policies/remote-work.md` | remote days, stipend, working abroad · `all` | q05, q06, q07 |
| `policies/it-security.md` | passwords, MFA, lost devices, AI tools · `all` | q08, q09, q17 |
| `policies/data-retention.md` | retention periods, legal hold · `all` | q10 |
| `policies/procurement.md` | approval thresholds, 3-way match · `finance`, `manager` | q11, q12 (access control) |
| `policies/compensation.md` | review cycle, merit budget · `hr` only | q13, q14, q18 (access control) |
| `../evals/golden.jsonl` | 18 questions: 13 answerable, 4 access-control, 1 unanswerable | eval gate |
| `../evals/thresholds.yaml` | release thresholds | eval gate |

Roles in the data: `employee`, `manager`, `finance`, `hr`. `tests/test_data.py` checks that every
policy parses, every golden question points at a real document and role, and every restricted
document is covered by at least one access-control case.
