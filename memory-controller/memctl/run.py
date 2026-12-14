"""CLI: run one memory policy over the workload and print a per-pass table.

    uv run python -m memctl.run                                   # controller, 6 passes, mock agent
    uv run python -m memctl.run --policy fixed-top3 --passes 1
    uv run python -m memctl.run --trace runs/trace.jsonl --table   # write every decision; print the score table
    uv run python -m memctl.run --agent claude --passes 3          # needs ANTHROPIC_API_KEY and --extra llm
"""
from __future__ import annotations

import argparse
from pathlib import Path

from .controller import FixedTopK, NoMemory, UCBController
from .runner import run

POLICIES = {"controller": UCBController, "fixed-top3": FixedTopK, "no-memory": NoMemory}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--policy", choices=POLICIES, default="controller")
    ap.add_argument("--passes", type=int, default=6)
    ap.add_argument("--agent", choices=["mock", "claude"], default="mock")
    ap.add_argument("--trace", type=Path)
    ap.add_argument("--table", action="store_true", help="print the controller's learned score table")
    a = ap.parse_args()
    agent = None
    if a.agent == "claude":
        from .llm import ClaudeAgent
        agent = ClaudeAgent()
    policy = POLICIES[a.policy]()
    print(f"{'pass':>4} {'success':>8} {'tok/task':>9} {'$/solved':>9}  actions")
    for r in run(policy, a.passes, agent, a.trace):
        acts = " ".join(f"{k}={v}" for k, v in sorted(r.actions.items()))
        print(f"{r.pass_no:>4} {r.success_rate:>8} {r.tokens_per_task:>9} {r.cost_per_solved:>9}  {acts}  failed={','.join(r.failed) or '-'}")
    if a.table and isinstance(policy, UCBController):
        print(policy.dump())
        print("learned:", {s: policy.best(s) for s in sorted(policy.table)})


if __name__ == "__main__":
    main()
