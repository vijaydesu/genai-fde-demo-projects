# AGENTS.md · Invoice Exception Agent

Guidance for any coding agent or engineer changing this project.

- Money math lives in `invoice_agent/matching.py` (plain code). The LLM explains; code decides amounts.
- Every write tool (`post_invoice`) is guarded twice: by the harness allowlist and by the ERP server's own limit.
- Never add a tool to `allowed_tools` without a test showing it is needed and safe.
- New business rule → add a test in `tests/` first, then change code.
- Keep prompts in `invoice_agent/prompts.py`; keep thresholds in `harness.yaml`, not in prompts.
- Run `pytest -q` before every commit.
