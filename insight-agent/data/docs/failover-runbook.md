# Runbook · ledger-db failover
Before promoting a replica, confirm replication lag is under 5 seconds. If lag is higher, keep the primary in read-only mode and page the database team.
After any failover, run the payments smoke test and watch the payment error rate for 30 minutes.
