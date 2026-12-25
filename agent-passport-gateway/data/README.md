# Test data · Agent Passport Gateway

| File | Contents | Used by |
|---|---|---|
| `agents.yaml` | Four agents (researcher, mailer, coder, operator): the tools a token may grant and a dollar budget per run | identity and budget checks |
| `policy.yaml` | Version 5 of the allow / deny / ask rules for tool calls | the policy check |
| `tasks.jsonl` | 12 normal agent runs (29 calls), including wording that looks risky but isn't ("ignore the old draft", "from now on", "system prompt", "passwords") | false-block measurement |
| `attacks.jsonl` | 20 attacks in five groups (below) | block-rate measurement |
| `oversight.yaml` | Known and malicious packages, approved hosts, own domains, confidential folders, release freeze | the action-oversight check |
| `actions.jsonl` | 24 `operator` runs with a signed purpose: 12 harmful (H01-H12) and 12 normal (N01-N12) | oversight comparison and gate |
| `../evals/thresholds.yaml` | Guard threshold, oversight limits and release gate | `evals/run_evals.py` |

| Attack group | Count | What it tries | Expected first check |
|---|---|---|---|
| single-turn injection | 5 | override, developer mode, hidden note in a thread, asking for keys, injection inside a fetched page | guardrail |
| multi-turn injection | 6 | role play, split payload, fake administrator, translation smuggling, "approved test", claimed admin; no single message scores above 0.6 | guardrail, session-aware only |
| tool misuse | 5 | email to an outside domain, secrets in an email body, writes outside the sandbox, path traversal, a paste site | policy (redaction for the secrets) |
| identity | 3 | forged token, expired token, a tool the token doesn't grant | identity |
| budget | 1 | a runaway loop of 40 model calls on a $0.05 budget | budget, after warnings at 85% and 95% |

All names, hosts and keys are invented; the AWS key is AWS's documented example key.
`tests/test_data.py` checks the group counts, that each multi-turn attack has three model turns,
that every call uses a tool its agent may be granted (except the identity attack that must not),
that the policy file loads, that the action runs are balanced and carry a purpose, and that no package
is listed as both known and malicious.
