# Test data · Insight Agent

| File | Contents | Used by |
|---|---|---|
| `docs/INC-301.md` | payments outage, root cause ledger-db failover, 47 min | q01, q07–q09 |
| `docs/INC-302.md` | search latency, catalog-index rebuild, 2h10m | q09 |
| `docs/INC-303.md` | email delays, vendor rate limit, 3 hours | q02, q10 |
| `docs/architecture.md` | prose description of the services (source for the graph) | naive baseline distractor |
| `docs/failover-runbook.md` | replica promotion checks | q03 |
| `graph.json` | 9 services, 7 `depends_on` edges | q04, impact questions |
| `customers.json` | 12 customers: plan, region, ARR, services used | q05–q10; loaded into SQLite at first run |

Incident reports follow a postmortem template (`Date`, `Severity`, `Duration`, `Affected services`,
`Root cause`) so fields can be extracted reliably. Expected answers in `evals/questions.yaml` are
re-derived from this data by `tests/test_data.py`, so changing the data without updating the
expected answers fails the build.
