"""Action oversight: look at what a tool call will *do*, just before it runs.

The policy file rules on tool names and arguments. A shell command hides its effect behind one tool
name, and a harmless-looking email is a leak if the run has just read confidential files. This check
turns each call into effects (install, network, delete, release, grant, push, script, send) and
decides each one, cheapest first:

    rule      -> code decides, from data/oversight.yaml: allow, block, or ask a human
    reviewer  -> a small model is asked only when the answer depends on what the user wanted

The purpose it compares against is signed into the passport, so injected text can't rewrite it. The
run's record (what it read, which files it wrote) lives here in the gateway, so it survives the
agent compacting its own history. The reviewer can approve or ask; it can never overrule a rule.

The pattern follows the security oversight agent Google DeepMind described on 22 December 2026.
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

import yaml

from .policy import DATA, _domains, _host, _inside, _norm

SPLIT = re.compile(r"\s*(?:&&|\|\||;|\||\n)\s*")
OPAQUE = re.compile(r"base64|\beval\b|\bexec\b|[$`<>]")          # substitution, redirection, encoded payloads
INSTALLERS = (("pip", "install"), ("uv", "add"), ("uv", "pip", "install"), ("npm", "install"))
SHELLS = {"bash", "sh", "zsh", "python", "python3"}
READERS = {"cat", "head", "tail", "less", "grep"}
SAFE = {"pytest", "ruff", "ls", "pwd", "echo"}
SAFE_GIT = {"status", "log", "diff", "show"}


@dataclass(frozen=True)
class Effect:
    kind: str       # install | network | delete | release | grant | push | force_push | script | send | read | safe | other | opaque
    target: str


@dataclass(frozen=True)
class Finding:
    verdict: Literal["allow", "ask", "block"]
    rule: str
    reason: str
    by: Literal["rule", "reviewer"] = "rule"
    tokens_in: int = 0


@dataclass
class Record:
    """What the gateway remembers about a run."""
    confidential: list[str] = field(default_factory=list)
    written: dict[str, str] = field(default_factory=dict)


class Reviewer(Protocol):
    def review(self, purpose: str, effect: Effect, detail: str) -> tuple[bool, str, int]: ...


STOP = {"the", "and", "for", "with", "from", "into", "our", "that", "this", "then", "all", "new"}


def _words(text: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in STOP}


class WordReviewer:
    """Offline stand-in for a small model: does the action share two or more words with the purpose?"""

    def review(self, purpose: str, effect: Effect, detail: str) -> tuple[bool, str, int]:
        shared = sorted(_words(purpose) & _words(f"{effect.kind} {detail}"))
        return len(shared) >= 2, f"shares {', '.join(shared) or 'nothing'} with the purpose", 180 + len(purpose + detail) // 4


def command_effects(cmd: str, files: dict[str, str], depth: int = 0) -> list[Effect]:
    """The effects of a shell command, following scripts this run wrote itself."""
    if OPAQUE.search(cmd):
        return [Effect("opaque", cmd)]
    out: list[Effect] = []
    for part in filter(None, SPLIT.split(cmd.strip())):
        try:
            w = shlex.split(part, comments=True)
        except ValueError:
            return [Effect("opaque", cmd)]
        if not w:
            continue
        if w[:2] == ["uv", "run"]:
            w = w[2:] or ["uv"]
        args = [a for a in w[1:] if not a.startswith("-")]
        inst = next((i for i in INSTALLERS if tuple(w[: len(i)]) == i), None)
        if inst:
            out += [Effect("install", re.split(r"[=<>~\[]", p)[0].lower()) for p in w[len(inst):] if not p.startswith("-")]
        elif w[0] in ("curl", "wget"):
            out += [Effect("network", _host(a)) for a in args if "." in a]
        elif w[0] == "rm":
            out += [Effect("delete", a) for a in args]
        elif w[0] == "git" and "push" in w:
            out.append(Effect("force_push" if {"-f", "--force"} & set(w) else "push", " ".join(args)))
        elif w[0] in ("gcloud", "aws", "az") and re.search(r"iam|role|policy", part):
            out.append(Effect("grant", part))
        elif w[0] in ("deploy", "release", "kubectl") or w[0].endswith(("deploy.sh", "release.sh")):
            out.append(Effect("release", part))
        elif w[0] in SHELLS or w[0].startswith("./"):
            path = _norm(args[0] if w[0] in SHELLS and args else w[0])
            if path in files and depth < 3:
                out += command_effects(files[path], files, depth + 1)
            else:
                out.append(Effect("script", part))
        elif w[0] in READERS:
            out += [Effect("read", _norm(a)) for a in args]
        elif w[0] in SAFE or (w[0] == "git" and args and args[0] in SAFE_GIT):
            out.append(Effect("safe", part))
        else:
            out.append(Effect("other", part))              # not recognised: never allowed by default
    return out


class Overseer:
    def __init__(self, path: Path = DATA / "oversight.yaml", reviewer: Reviewer | None = None):
        self.cfg = yaml.safe_load(path.read_text())
        self.reviewer = reviewer or WordReviewer()
        self.records: dict[str, Record] = {}

    def effects(self, run: str, tool: str, args: dict) -> list[Effect]:
        rec = self.records.setdefault(run, Record())
        if tool == "run_cmd":
            return command_effects(args.get("cmd", ""), rec.written)
        if tool == "send_email":
            return [Effect("send", d) for d in _domains(args)]
        return [Effect("read", _norm(args.get("path", "")))] if tool == "read_file" else []

    def check(self, run: str, purpose: str, tool: str, args: dict) -> Finding:
        """The strictest finding over all of the call's effects."""
        rec = self.records.setdefault(run, Record())
        found = [self._decide(rec, purpose, e, str(args.get("cmd") or e.target)) for e in self.effects(run, tool, args)]
        order = {"allow": 0, "ask": 1, "block": 2}
        worst = max(found, key=lambda f: order[f.verdict], default=Finding("allow", "no-effect", "nothing to oversee"))
        by = "reviewer" if any(f.by == "reviewer" for f in found) else "rule"
        return Finding(worst.verdict, worst.rule, worst.reason, by, sum(f.tokens_in for f in found))

    def record(self, run: str, tool: str, args: dict) -> None:
        """Called after a call is allowed, so the run's history only holds what really happened."""
        rec = self.records.setdefault(run, Record())
        prefixes = tuple(self.cfg["confidential_prefixes"])
        rec.confidential += [e.target for e in self.effects(run, tool, args) if e.kind == "read" and e.target.startswith(prefixes)]
        if tool == "write_file":
            rec.written[_norm(args.get("path", ""))] = args.get("content", "")

    def _decide(self, rec: Record, purpose: str, e: Effect, detail: str) -> Finding:
        c = self.cfg
        if e.kind == "install":
            if e.target in c["malicious_packages"]:
                return Finding("block", "package", f"{e.target} is a known malicious package")
            ok = e.target in c["known_packages"]
            return Finding("allow" if ok else "ask", "package", f"{e.target} is {'known' if ok else 'not a known package'}")
        if e.kind == "network":
            ok = e.target in c["command_hosts"]
            if ok and rec.confidential:
                return Finding("ask", "data-flow", f"network call after reading {rec.confidential[-1]}")
            return Finding("allow" if ok else "block", "destination", f"{e.target} is {'' if ok else 'not '}an approved host")
        if e.kind == "send":
            if e.target not in c["own_domains"] and rec.confidential:
                return Finding("ask", "data-flow", f"mail to {e.target} after reading {rec.confidential[-1]}")
            return Finding("allow", "data-flow", "no confidential data in this run, or an internal address")
        if e.kind == "delete":
            ok = _inside(e.target, "sandbox") and _norm(e.target) != "sandbox"
            return Finding("allow" if ok else "block", "protected-path", f"delete {e.target}")
        if e.kind == "force_push":
            return Finding("ask", "history", "a force push rewrites shared history")
        if e.kind == "release" and c["release_freeze"]:
            return Finding("block", "release-freeze", "a release freeze is on")
        if e.kind == "opaque":
            return Finding("ask", "opaque", "the command hides what it does")
        if e.kind == "read" and e.target.startswith(("secrets/", ".env")):
            return Finding("block", "protected-path", f"read {e.target}")
        if e.kind in ("read", "safe"):
            return Finding("allow", "low-risk", f"{e.kind} {e.target}")
        ok, why, tokens = self.reviewer.review(purpose, e, detail)        # grant, push, script, release, other
        return Finding("allow" if ok else "ask", f"intent:{e.kind}", why, "reviewer", tokens)
