"""Policy as code: deterministic allow / deny / ask rules for tool calls, from a versioned YAML file.

The model guardrail can only advise. This file makes the final call on actions, so every allow or
deny can be explained by pointing at one rule.
"""
from __future__ import annotations

import posixpath
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import yaml

DATA = Path(__file__).resolve().parent.parent / "data"


def _norm(path: str) -> str:
    return posixpath.normpath(path.replace("\\", "/"))


def _inside(path: str, root: str) -> bool:
    p = _norm(path)
    if p.startswith("/") or p == ".." or p.startswith("../"):
        return False
    return root == "." or p == root or p.startswith(root.rstrip("/") + "/")


def _host(url: str) -> str:
    return urlparse(url if "://" in url else f"https://{url}").hostname or ""


def _domains(args: dict) -> list[str]:
    return [a.rsplit("@", 1)[-1].lower() for a in args.get("to", [])]


CONDITIONS = {
    "path_prefix_any": lambda a, v: any(_norm(a.get("path", "")).startswith(x) for x in v),
    "path_inside": lambda a, v: _inside(a.get("path", ""), v),
    "host_in": lambda a, v: _host(a.get("url", "")) in v,
    "any_recipient_outside": lambda a, v: any(d not in v for d in _domains(a)),
    "attachment_prefix_any": lambda a, v: any(_norm(f).startswith(x) for f in a.get("attachments", []) for x in v),
}


@dataclass
class Ruling:
    effect: str          # allow | deny | ask
    reason: str
    rule: int | None     # index in the file; None = default deny


class Policy:
    def __init__(self, path: Path = DATA / "policy.yaml"):
        raw = yaml.safe_load(path.read_text())
        self.version = raw["version"]
        self.rules = raw["rules"]
        for r in self.rules:
            unknown = set(r.get("when", {})) - set(CONDITIONS)
            if unknown:
                raise ValueError(f"unknown condition {unknown} in policy rule {r}")

    def evaluate(self, tool: str, args: dict) -> Ruling:
        for i, r in enumerate(self.rules):
            if r["tool"] != tool:
                continue
            if all(CONDITIONS[c](args, v) for c, v in r.get("when", {}).items()):
                return Ruling(r["effect"], r.get("reason", f"rule {i} {r['effect']}s {tool}"), i)
        return Ruling("deny", f"no rule allows {tool}", None)
