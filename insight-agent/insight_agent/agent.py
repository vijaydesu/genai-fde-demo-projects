"""Agentic RAG as a LangGraph state machine.

  plan ─► decide ─┬─ tool call ─► act (MCP) ─► grade ─► decide …      (loop, max 10 tool calls)
                  └─ enough ────► answer ─► verify ─┬─ grounded ─► END
                                                    └─ not grounded ─► abstain

* plan     : typed Plan (incidents, services, needs, filters)
* decide   : the policy picks ONE next tool call from what is known so far
* act      : calls the MCP knowledge server through an allowlisted, budgeted gateway
* grade    : relevance grading + fact extraction; weak search results trigger a query rewrite
* verify   : every name and number in the answer must trace back to collected evidence
"""
from __future__ import annotations

import json
import operator
import re
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from .policy import Plan

ALLOWED_TOOLS = {"search_docs", "read_doc", "graph_neighbors", "sql_query", "sql_schema"}
MAX_TOOL_CALLS = 10
MIN_COVERAGE = 0.5


class AgentState(TypedDict, total=False):
    question: str
    plan: dict
    facts: dict
    pending: dict | None
    last: dict
    evidence: list[dict]
    tool_calls: int
    answer: str
    citations: list[str]
    verified: bool
    problems: list[str]
    trace: Annotated[list[str], operator.add]


class Gateway:
    """Allowlist + budget + call log in front of the MCP client."""

    def __init__(self, client):
        self.client = client
        self.calls: list[dict] = []

    async def call(self, tool: str, args: dict) -> dict:
        if tool not in ALLOWED_TOOLS:
            raise PermissionError(f"tool {tool!r} not allowed")
        res = await self.client.call_tool(tool, args)
        text = "".join(getattr(c, "text", "") for c in res.content)
        data = json.loads(text) if text else {}
        self.calls.append({"tool": tool, "args": args})
        return data


def build_agent(gateway: Gateway, policy):
    async def plan(s: AgentState) -> dict:
        p = policy.plan(s["question"])
        facts = {"incidents": {}, "graph": {}, "sql": {}, "doc_lookup": {}}
        return {"plan": p.model_dump(), "facts": facts, "evidence": [], "tool_calls": 0,
                "trace": [f"plan: needs={p.needs} incidents={p.incidents} services={p.services}"]}

    async def decide(s: AgentState) -> dict:
        if s["tool_calls"] >= MAX_TOOL_CALLS:
            return {"pending": None, "trace": ["decide: tool budget reached, answering with what I have"]}
        call = policy.next_step(s)
        if call is None:
            return {"pending": None, "trace": ["decide: enough evidence"]}
        return {"pending": call.model_dump(), "trace": [f"decide: {call.tool}({_short(call.args)}) because {call.why}"]}

    async def act(s: AgentState) -> dict:
        c = s["pending"]
        data = await gateway.call(c["tool"], c["args"])
        return {"last": {"tool": c["tool"], "args": c["args"], "data": data}, "tool_calls": s["tool_calls"] + 1}

    async def grade(s: AgentState) -> dict:
        """Relevance grading and fact extraction. Pure code: cheap, deterministic, testable."""
        last, plan = s["last"], Plan(**s["plan"])
        facts = json.loads(json.dumps(s["facts"]))
        ev = list(s["evidence"])
        tool, data, args = last["tool"], last["data"], last["args"]
        note = ""
        if tool == "search_docs":
            target = next((i for i in plan.incidents if i in args["query"].upper() and facts["incidents"].get(i, {}).get("affected") is None), None)
            hits = data.get("hits", [])
            if target:
                info = facts["incidents"].setdefault(target, {})
                info["searches"] = info.get("searches", 0) + 1
                good = [h for h in hits if target in h["doc_id"].upper() or target in h["title"].upper()]
                if good:
                    info["read_candidate"] = good[0]["doc_id"]; note = f"relevant: {good[0]['doc_id']}"
                elif info["searches"] >= 2:
                    info["missing"] = True; note = f"no report for {target} after {info['searches']} searches: will abstain"
                else:
                    note = f"no hit mentions {target}: rewrite the query"
            else:
                dl = facts["doc_lookup"]
                dl["searches"] = dl.get("searches", 0) + 1
                good = [h for h in hits if h["coverage"] >= MIN_COVERAGE]
                if good:
                    dl["read_candidate"] = good[0]["doc_id"]; note = f"relevant: {good[0]['doc_id']} (coverage {good[0]['coverage']})"
                else:
                    dl["done"] = dl["searches"] >= 2
                    note = "all hits below coverage threshold: " + ("give up" if dl["done"] else "rewrite the query")
        elif tool == "read_doc" and data.get("found"):
            text = data["text"]
            ev.append({"kind": "doc", "ref": f"doc:{data['doc_id']}", "content": text})
            m_inc = re.search(r"\b(INC-\d+)\b", text)
            if m_inc and m_inc.group(1) in plan.incidents:
                info = facts["incidents"].setdefault(m_inc.group(1), {})
                info.update(doc_id=data["doc_id"], read_candidate=None,
                            affected=[x.strip() for x in re.search(r"Affected services?:\s*(.+)", text).group(1).split(",")],
                            root_cause=re.search(r"Root cause:\s*(.+)", text).group(1).strip(),
                            duration=re.search(r"Duration:\s*(.+)", text).group(1).strip())
                note = f"extracted: affected={info['affected']}"
            else:
                facts["doc_lookup"].update(text=text, doc_id=data["doc_id"], done=True)
                note = "stored document text"
        elif tool == "graph_neighbors":
            facts["graph"][args["entity"]] = data.get("results", [])
            ev.append({"kind": "graph", "ref": "graph", "content": json.dumps(data)})
            note = f"{args['entity']} ← {[r['service'] for r in data.get('results', [])]}"
        elif tool == "sql_query":
            if not data.get("ok"):
                note = f"SQL refused: {data.get('error')}"
            else:
                key = next((i for i in plan.incidents if i not in facts["sql"] and facts["incidents"].get(i, {}).get("affected")), "filter")
                facts["sql"][key] = data["rows"]
                ev.append({"kind": "sql", "ref": "sql", "content": json.dumps(data["rows"])})
                note = f"{data['row_count']} rows → {key}"
        return {"facts": facts, "evidence": ev, "trace": [f"grade[{tool}]: {note}"]}

    async def answer(s: AgentState) -> dict:
        text, cites = policy.write_answer(s)
        return {"answer": text, "citations": cites}

    async def verify(s: AgentState) -> dict:
        problems = verify_grounding(s["answer"], s["citations"], s["evidence"])
        trace = ["verify: grounded" if not problems else "verify: FAILED " + "; ".join(problems)]
        if problems:
            return {"verified": False, "problems": problems, "answer": "I don't know. I couldn't support an answer with the evidence I found.", "trace": trace}
        return {"verified": True, "problems": [], "trace": trace}

    g = StateGraph(AgentState)
    for name, fn in [("plan", plan), ("decide", decide), ("act", act), ("grade", grade), ("answer", answer), ("verify", verify)]:
        g.add_node(name, fn)
    g.add_edge(START, "plan")
    g.add_edge("plan", "decide")
    g.add_conditional_edges("decide", lambda s: "act" if s.get("pending") else "answer", ["act", "answer"])
    g.add_edge("act", "grade")
    g.add_edge("grade", "decide")
    g.add_edge("answer", "verify")
    g.add_edge("verify", END)
    return g.compile()


def verify_grounding(answer: str, citations: list[str], evidence: list[dict]) -> list[str]:
    """Groundedness check: cited sources were collected, numbers and customer names come from evidence."""
    if answer.startswith("I don't know") or answer.startswith("I can only read"):
        return []
    problems = []
    refs = {e["ref"] for e in evidence}
    for c in citations:
        if c not in refs:
            problems.append(f"citation {c} was never retrieved")
    if not citations:
        problems.append("no citations")
    blob = " ".join(e["content"] for e in evidence)
    sql_rows = [r for e in evidence if e["kind"] == "sql" for r in json.loads(e["content"])]
    sums = {sum(r["arr"] for r in json.loads(e["content"]) if "arr" in r) for e in evidence if e["kind"] == "sql"}
    for num in re.findall(r"\$?(\d[\d,]*)", re.sub(r"\[[^\]]+\]|INC-\d+", "", answer)):
        n = int(num.replace(",", ""))
        if str(n) not in blob and num not in blob and n not in sums and n != len(sql_rows) and \
                n not in {len(json.loads(e["content"])) for e in evidence if e["kind"] == "sql"}:
            problems.append(f"number {num} not found in evidence")
    for name in re.findall(r"\b([A-Z][a-z]+ [A-Z][a-z]+)\b", answer):
        if any(name == r.get("name") for r in sql_rows) or name in blob:
            continue
        if name.split()[0] in {"The", "Their", "There", "Order"}:
            continue
        problems.append(f"name {name!r} not in evidence")
    return problems


def _short(args: dict) -> str:
    s = ", ".join(f"{k}={v}" for k, v in args.items())
    return s if len(s) < 90 else s[:87] + "..."


async def ask(agent, question: str) -> dict:
    s = await agent.ainvoke({"question": question, "trace": []}, {"recursion_limit": 60})
    return {"question": question, "answer": s["answer"], "citations": s.get("citations", []), "verified": s.get("verified"),
            "tool_calls": s.get("tool_calls", 0), "trace": s.get("trace", [])}
