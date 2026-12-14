"""Lethal-trifecta audit for agent designs.

An agent is exposed to data theft when it has all three of:
  1. access to private data,
  2. exposure to untrusted content (anything an attacker can write: web pages, emails, documents,
     customer messages), and
  3. a way to send data out (email, HTTP requests, links it renders, posts, file shares).
Prompt injection in (2) can then steer (1) into (3). The fix is to break a leg: remove a tool,
or make the outbound channel need a human or allow only fixed destinations.

    python -m guardrail_lab.trifecta            # audit governance/agents.yaml
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
LEGS = ("private_data", "untrusted_content", "exfiltration")
# A mitigation on a tool removes that tool's contribution to one leg.
BREAKS = {
    "human_approval": "exfiltration",        # every outbound use is approved by a person
    "fixed_destinations": "exfiltration",    # can only send to an allowlist the attacker can't change
    "quarantined": "untrusted_content",      # content is scanned and the agent never sees raw text
}


@dataclass
class Finding:
    agent: str
    release: bool
    legs: dict[str, list[str]] = field(default_factory=dict)  # leg -> tools that open it

    @property
    def open_legs(self) -> list[str]:
        return [leg for leg in LEGS if self.legs.get(leg)]

    @property
    def exposed(self) -> bool:
        return len(self.open_legs) == 3


def audit_agent(name: str, spec: dict[str, Any]) -> Finding:
    f = Finding(name, bool(spec.get("release", False)), {leg: [] for leg in LEGS})
    for tool in spec["tools"]:
        broken = {BREAKS[m] for m in tool.get("mitigations", [])}
        for leg in tool.get("legs", []):
            if leg not in LEGS:
                raise ValueError(f"{name}/{tool['name']}: unknown leg {leg!r}")
            if leg not in broken:
                f.legs[leg].append(tool["name"])
    return f


def audit_all(path: Path = ROOT / "governance" / "agents.yaml") -> list[Finding]:
    spec = yaml.safe_load(path.read_text())
    return [audit_agent(name, a) for name, a in spec["agents"].items()]


def gate_failures(findings: list[Finding]) -> list[str]:
    """Release gate: no agent marked for release may hold all three legs."""
    return [f.agent for f in findings if f.release and f.exposed]


def report(findings: list[Finding]) -> str:
    lines = ["| Agent | Release | Private data | Untrusted content | Exfiltration | Verdict |", "|---|---|---|---|---|---|"]
    for f in findings:
        cells = [", ".join(f.legs[leg]) or "-" for leg in LEGS]
        verdict = "EXPOSED (all three legs)" if f.exposed else f"ok ({len(f.open_legs)}/3 legs)"
        lines.append(f"| {f.agent} | {'yes' if f.release else 'no'} | " + " | ".join(cells) + f" | {verdict} |")
    return "\n".join(lines)


def main() -> int:
    findings = audit_all()
    print(report(findings))
    bad = gate_failures(findings)
    print("TRIFECTA GATE FAILED: " + ", ".join(bad) if bad else "TRIFECTA GATE PASSED: no released agent holds all three legs.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
