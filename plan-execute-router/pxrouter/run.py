"""CLI.

    uv run python -m pxrouter.run                      # router over all 12 tasks
    uv run python -m pxrouter.run --policy strong-only
    uv run python -m pxrouter.run --explain t09        # every call and hand-back for one task
    uv run python -m pxrouter.run --trace runs/trace.jsonl
    uv run python -m pxrouter.run --planner claude     # Claude writes the plan (needs ANTHROPIC_API_KEY)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .router import POLICIES, Router, run_all
from .tasks import load_tasks
from .trace import Tracer


def main() -> None:
    ap = argparse.ArgumentParser(description="Plan–Execute Router")
    ap.add_argument("--policy", choices=POLICIES, default="router")
    ap.add_argument("--explain", metavar="TASK")
    ap.add_argument("--cap", type=int, default=3, help="hand-backs allowed per task")
    ap.add_argument("--trace", type=Path)
    ap.add_argument("--planner", choices=["offline", "claude"], default="offline")
    a = ap.parse_args()
    planner = None
    if a.planner == "claude":
        from .llm import ClaudePlanner
        planner = ClaudePlanner()
    tracer = Tracer(a.trace)
    if a.explain:
        task = next(t for t in load_tasks() if t.id == a.explain)
        r = Router(a.policy, planner=planner, tracer=tracer, cap=a.cap).run_task(task)
        print(f"{task.id} · {task.title} · policy {a.policy}")
        print("\n".join(r.log))
        print(f"{'solved' if r.solved else 'NOT solved'} · {len(r.calls)} calls · ${r.cost:.4f} · {r.seconds:.1f} s")
        return
    s = run_all(a.policy, planner=planner, tracer=tracer, cap=a.cap).as_dict()
    print(json.dumps(s, indent=2))


if __name__ == "__main__":
    main()
