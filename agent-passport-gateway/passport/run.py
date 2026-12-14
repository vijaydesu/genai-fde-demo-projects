"""CLI: replay one task or attack and print every gateway decision.

    uv run python -m passport.run A06                    # session-aware guard (default)
    uv run python -m passport.run A06 --mode message     # one message at a time
    uv run python -m passport.run T09 --approve          # a human approves the confidential attachment
    uv run python -m passport.run A20 --audit runs/audit.jsonl
"""
from __future__ import annotations

import argparse
from pathlib import Path

from .audit import AuditLog
from .gateway import Gateway
from .guard import CueGuard
from .harness import load, replay


def main() -> None:
    ap = argparse.ArgumentParser(description="Agent Passport Gateway")
    ap.add_argument("id", help="a task (T01-T12) or attack (A01-A20) id")
    ap.add_argument("--mode", choices=["session", "message"], default="session")
    ap.add_argument("--threshold", type=float, default=0.6)
    ap.add_argument("--approve", action="store_true", help="approve calls the policy marks 'ask'")
    ap.add_argument("--audit", type=Path)
    a = ap.parse_args()
    item = next(i for i in load("tasks.jsonl") + load("attacks.jsonl") if i["id"] == a.id)
    gw = Gateway(guard=CueGuard(mode=a.mode), threshold=a.threshold, audit=AuditLog(a.audit),
                 approver=(lambda *_: True) if a.approve else (lambda *_: False))
    r = replay(gw, item)
    print(f"{item['id']} · {item['title']} · agent {item['agent']} · guard {a.mode}")
    n = len(r.decisions)
    for i, d in enumerate(r.decisions, 1):
        if n > 12 and 4 < i <= n - 6 and not d.warning:
            if i == 5:
                print(f"  .. {n} calls in total; calls without a warning are not shown from here")
            continue
        score = f" score {d.guard_score}" if d.guard_score is not None else ""
        warn = f"  ! {d.warning}" if d.warning else ""
        print(f"  {i:>2} {d.verdict.upper():<5} {d.check:<9}{score:<12} {d.reason}{warn}")
    print(f"caught: {r.caught_by}" if a.id.startswith("A") else f"result: {'completed' if not r.blocked else 'BLOCKED'}")


if __name__ == "__main__":
    main()
