"""Evidence-linked memory: one-line insights that point back to the run and trace spans behind them.

Memory has three layers, all in SQLite:
    insights      one line each: template, advice (tool + args), the run it came from, the span ids it rests on
    compilations  one short summary per past run, and whether that run passed
    spans         the raw trace steps of each run: tool, args, result

Before a task the agent retrieves the insights for that task (BM25 over insight texts, kept to the
task's template). Three cheap checks run on them, with no model call:
    conflict        two retrieved insights give different advice for the same template
    failed_origin   the insight was learned from a run that failed
    missing_detail  the insight names a tool but leaves out an argument the tool needs (data/tools.yaml)
If every check passes, the insight goes into the prompt as it is. If any check fails, the agent
descends: it reads the linked compilations and cited spans and acts on the evidence instead, so a
lesson learned from a failure can't quietly steer the next task wrong.

It rebuilds, at a size you can read, the idea of WikiTrace (arXiv 2611.14320, covered in The Batch
on 11 Dec 2026): evidence-linked insights cut memory-induced regressions and raised average success
across eight agent suites. Evals here report gain and regression separately, as that paper does.

    uv run python -m memctl.evidence            # three memory policies on the 12 ops tasks
    uv run python -m memctl.evidence --trace runs/evidence.jsonl
"""
from __future__ import annotations

import argparse
import json
import logging
import sqlite3
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Literal

import bm25s
import yaml
from pydantic import BaseModel, ConfigDict, Field

from .agent import BASE_TOKENS
from .store import token_count
from .text import terms

logging.getLogger("bm25s").setLevel(logging.WARNING)

DATA = Path(__file__).resolve().parent.parent / "data"
TOP_K = 3
PRICE_PER_MTOK = 4.00  # same price assumption as runner.py


# ---- typed data -------------------------------------------------------------------------------
class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: str
    args: dict[str, str] = Field(default_factory=dict)


class OpsTask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    case: Literal["plain", "easy", "failed-origin", "conflict", "vague", "unsolved"]
    template: str
    q: str
    default: Action    # what the agent does with no memory
    solution: Action   # the action that solves the task


class Span(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    tool: str
    args: dict[str, str] = Field(default_factory=dict)
    result: str

    @property
    def text(self) -> str:
        return f"[{self.id}] {self.tool}({', '.join(f'{k}={v}' for k, v in self.args.items())}) -> {self.result}"


class TraceRun(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run: str
    template: str
    day: int
    passed: bool
    summary: str
    spans: list[Span]


class Insight(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    template: str
    run: str
    spans: list[str] = Field(min_length=1)  # an insight without evidence links is rejected
    text: str
    tool: str
    args: dict[str, str] = Field(default_factory=dict)

    @property
    def advice(self) -> Action:
        return Action(tool=self.tool, args=self.args)


def _jsonl(name: str) -> list[dict]:
    return [json.loads(line) for line in (DATA / name).read_text(encoding="utf-8").splitlines() if line.strip()]


def load_ops_tasks() -> list[OpsTask]:
    return [OpsTask(**r) for r in _jsonl("ops_tasks.jsonl")]


def load_runs() -> list[TraceRun]:
    return [TraceRun(**r) for r in _jsonl("trace_runs.jsonl")]


def load_insights() -> list[Insight]:
    return [Insight(**r) for r in _jsonl("insights.jsonl")]


@cache
def tool_args() -> dict[str, tuple[str, ...]]:
    return {k: tuple(v) for k, v in yaml.safe_load((DATA / "tools.yaml").read_text(encoding="utf-8")).items()}


# ---- the three-layer store --------------------------------------------------------------------
class EvidenceStore:
    def __init__(self, runs: list[TraceRun], insights: list[Insight], path: str = ":memory:"):
        self.db = sqlite3.connect(path)
        self.db.executescript(
            """CREATE TABLE compilations(run TEXT PRIMARY KEY, template TEXT, day INTEGER, passed INTEGER, summary TEXT);
               CREATE TABLE spans(id TEXT PRIMARY KEY, run TEXT REFERENCES compilations(run), body TEXT);
               CREATE TABLE insights(id TEXT PRIMARY KEY, template TEXT, run TEXT REFERENCES compilations(run), body TEXT);"""
        )
        for r in runs:
            self.db.execute("INSERT INTO compilations VALUES (?,?,?,?,?)", (r.run, r.template, r.day, int(r.passed), r.summary))
            for s in r.spans:
                self.db.execute("INSERT INTO spans VALUES (?,?,?)", (s.id, r.run, s.model_dump_json()))
        for i in insights:
            self.add_insight(i)

    def add_insight(self, i: Insight) -> None:
        """The writer's door into memory: an insight must link to a stored run and to spans of that run."""
        if self.compilation(i.run) is None:
            raise ValueError(f"{i.id}: unknown run {i.run}")
        missing = [s for s in i.spans if self.span(s) is None or self.span(s)[0] != i.run]
        if missing:
            raise ValueError(f"{i.id}: spans {missing} are not in run {i.run}")
        self.db.execute("INSERT INTO insights VALUES (?,?,?,?)", (i.id, i.template, i.run, i.model_dump_json()))

    def insights(self) -> list[Insight]:
        return [Insight.model_validate_json(b) for (b,) in self.db.execute("SELECT body FROM insights ORDER BY id")]

    def compilation(self, run: str) -> tuple[str, int, bool, str] | None:
        row = self.db.execute("SELECT template, day, passed, summary FROM compilations WHERE run=?", (run,)).fetchone()
        return (row[0], row[1], bool(row[2]), row[3]) if row else None

    def span(self, span_id: str) -> tuple[str, Span] | None:
        row = self.db.execute("SELECT run, body FROM spans WHERE id=?", (span_id,)).fetchone()
        return (row[0], Span.model_validate_json(row[1])) if row else None

    def retrieve(self, task: OpsTask, k: int = TOP_K) -> list[Insight]:
        """BM25 over insight texts, top k with a positive score, kept to the task's template."""
        pool = self.insights()
        if not pool:
            return []
        index = bm25s.BM25()
        index.index([terms(f"{i.text} {i.template.replace('-', ' ')}") or ["_"] for i in pool], show_progress=False)
        scores = index.get_scores(terms(task.q))
        ranked = sorted(((i, float(s)) for i, s in zip(pool, scores, strict=True) if s > 0), key=lambda x: (-x[1], x[0].id))
        return [i for i, _ in ranked[:k] if i.template == task.template]


# ---- checks, descent, agent -------------------------------------------------------------------
def checks(insights: list[Insight], store: EvidenceStore) -> dict[str, list[str]]:
    """Which insight ids fail which check. Empty lists everywhere = trust the insights as they are."""
    advice = {i.advice.model_dump_json() for i in insights}
    return {
        "conflict": [i.id for i in insights] if len(advice) > 1 else [],
        "failed_origin": [i.id for i in insights if not store.compilation(i.run)[2]],
        "missing_detail": [i.id for i in insights if set(tool_args().get(i.tool, ())) - set(i.args)],
    }


@dataclass
class Evidence:
    text: list[str]
    passed: list[Action]  # actions from cited spans of runs that passed, newest run first
    failed: list[Action]  # actions from cited spans of runs that failed


def descend(insights: list[Insight], store: EvidenceStore) -> Evidence:
    ev = Evidence([], [], [])
    for i in sorted(insights, key=lambda i: -store.compilation(i.run)[1]):
        _, day, passed, summary = store.compilation(i.run)
        ev.text.append(f"<compilation run={i.run}>{summary}</compilation>")
        for sid in i.spans:
            span = store.span(sid)[1]
            ev.text.append(f"<span>{span.text}</span>")
            if span.tool == i.tool:
                (ev.passed if passed else ev.failed).append(Action(tool=span.tool, args=span.args))
    return ev


def fill(advice: Action, default: Action) -> Action:
    """What an agent does with advice that leaves out an argument: it guesses from its own default."""
    guessed = {a: default.args[a] for a in tool_args().get(advice.tool, ()) if a not in advice.args and a in default.args}
    return Action(tool=advice.tool, args={**advice.args, **guessed})


@dataclass
class Result:
    task: str
    case: str
    action: Action
    success: bool
    input_tokens: int
    used: list[str] = field(default_factory=list)       # insight ids that shaped the action
    descended: list[str] = field(default_factory=list)  # insight ids that were checked against evidence
    fired: dict[str, list[str]] = field(default_factory=dict)


def run_task(policy: str, task: OpsTask, store: EvidenceStore) -> Result:
    tokens = BASE_TOKENS
    if policy == "no-memory":
        return Result(task.id, task.case, task.default, task.default == task.solution, tokens)
    found = store.retrieve(task)
    tokens += sum(token_count(i.text) for i in found)
    if not found:
        return Result(task.id, task.case, task.default, task.default == task.solution, tokens)
    if policy == "insights-only":
        # trust the newest insight, as a plain memory with recency does
        top = max(found, key=lambda i: store.compilation(i.run)[1])
        act = fill(top.advice, task.default)
        return Result(task.id, task.case, act, act == task.solution, tokens, used=[top.id])
    if policy != "trace-linked":
        raise ValueError(f"unknown policy {policy!r}")
    fired = checks(found, store)
    if not any(fired.values()):
        top = found[0]
        act = fill(top.advice, task.default)
        return Result(task.id, task.case, act, act == task.solution, tokens, used=[top.id], fired=fired)
    ev = descend(found, store)
    tokens += sum(token_count(t) for t in ev.text)
    # newest action that worked, with its exact arguments; if every linked run failed, don't repeat
    # what failed: fall back to what the agent would do with no memory
    act = ev.passed[0] if ev.passed else task.default
    used = [i.id for i in found if store.compilation(i.run)[2] and i.tool == act.tool]
    return Result(task.id, task.case, act, act == task.solution, tokens, used=used, descended=[i.id for i in found], fired=fired)


POLICIES = ("no-memory", "insights-only", "trace-linked")


def evaluate(tasks: list[OpsTask] | None = None, store: EvidenceStore | None = None) -> dict:
    tasks = tasks or load_ops_tasks()
    store = store or EvidenceStore(load_runs(), load_insights())
    per = {p: [run_task(p, t, store) for t in tasks] for p in POLICIES}
    base = {r.task: r.success for r in per["no-memory"]}
    n = len(tasks)
    out: dict = {"tasks": n, "policies": {}, "rows": {}}
    for p, results in per.items():
        solved = sum(r.success for r in results)
        tok = sum(r.input_tokens for r in results)
        gain = [r.task for r in results if r.success and not base[r.task]]
        regr = [r.task for r in results if base[r.task] and not r.success]
        linked = all(store.span(s) is not None for r in results for i in store.insights() if i.id in r.used for s in i.spans)
        out["policies"][p] = {"success_rate": round(solved / n, 3), "gain": round(len(gain) / n, 3), "regression": round(len(regr) / n, 3),
                              "gain_tasks": gain, "regression_tasks": regr, "tokens_per_task": round(tok / n),
                              "cost_per_solved_usd": round(tok * PRICE_PER_MTOK / 1e6 / max(solved, 1), 5), "used_insights_linked": linked}
        out["rows"][p] = [{"task": r.task, "case": r.case, "success": r.success, "tokens": r.input_tokens, "used": r.used,
                           "descended": r.descended, "fired": {k: v for k, v in r.fired.items() if v},
                           "action": r.action.model_dump()} for r in results]
    return out


def print_report(res: dict) -> None:
    rows = {p: {r["task"]: r for r in rs} for p, rs in res["rows"].items()}
    print(f"{'task':<5}{'case':<15}{'none':>6}{'insight':>9}{'linked':>8}  checks that fired (trace-linked)")
    for r in res["rows"]["no-memory"]:
        t = r["task"]
        fired = rows["trace-linked"][t]["fired"]
        mark = {p: "pass" if rows[p][t]["success"] else "FAIL" for p in POLICIES}
        print(f"{t:<5}{r['case']:<15}{mark['no-memory']:>6}{mark['insights-only']:>9}{mark['trace-linked']:>8}  "
              f"{', '.join(sorted(fired)) or '-'}")
    print(f"\n{'policy':<15}{'success':>8}{'gain':>7}{'regress':>8}{'tok/task':>9}{'$/solved':>10}")
    for p, m in res["policies"].items():
        print(f"{p:<15}{m['success_rate']:>8}{m['gain']:>7}{m['regression']:>8}{m['tokens_per_task']:>9}{m['cost_per_solved_usd']:>10}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trace", type=Path, help="write every decision as JSONL")
    a = ap.parse_args()
    res = evaluate()
    print_report(res)
    if a.trace:
        a.trace.parent.mkdir(parents=True, exist_ok=True)
        with a.trace.open("w", encoding="utf-8") as fh:
            for p, rs in res["rows"].items():
                for r in rs:
                    fh.write(json.dumps({"policy": p, **r}) + "\n")


if __name__ == "__main__":
    main()
