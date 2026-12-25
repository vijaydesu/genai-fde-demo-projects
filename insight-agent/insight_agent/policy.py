"""The agent's "brain": plan the question, choose the next tool call, rewrite weak queries,
and write the final answer from collected evidence.

* MockPolicy  - deterministic, offline. A scripted policy that follows the same contract an LLM
                would (typed Plan, typed ToolCall), so the graph, tools, grading, verification and
                evals all run for real in CI without a key.
* ClaudePolicy - asks Claude for the same typed outputs (JSON validated with Pydantic). Set
                ANTHROPIC_API_KEY to use it.
"""
from __future__ import annotations

import json
import os
import re
from typing import Optional

from pydantic import BaseModel

KNOWN_SERVICES = ["checkout", "search", "notifications", "public-api", "payments", "ledger-db", "fraud-score", "catalog-index", "email-vendor"]
PLANS, REGIONS = ["enterprise", "growth", "starter"], ["EU", "NA", "APAC"]


class Plan(BaseModel):
    incidents: list[str] = []
    services: list[str] = []
    needs: list[str] = []            # root_cause, duration, customers, arr, compare, dependents, count, list, doc_lookup
    plan_filter: Optional[str] = None
    region_filter: Optional[str] = None
    service_filter: Optional[str] = None
    write_intent: bool = False


class ToolCall(BaseModel):
    tool: str
    args: dict
    why: str


def impacted_customers_sql(services: list[str]) -> str:
    quoted = ", ".join("'" + s.replace("'", "") + "'" for s in sorted(services))
    return ("SELECT c.name, c.arr, GROUP_CONCAT(s.service) AS via FROM customers c "
            "JOIN customer_services s ON s.customer_id = c.id "
            f"WHERE s.service IN ({quoted}) GROUP BY c.id ORDER BY c.arr DESC")


def filter_sql(plan: Plan, count: bool) -> str:
    where = []
    if plan.plan_filter:
        where.append(f"c.plan = '{plan.plan_filter}'")
    if plan.region_filter:
        where.append(f"c.region = '{plan.region_filter}'")
    join = ""
    if plan.service_filter:
        join = " JOIN customer_services s ON s.customer_id = c.id"
        where.append(f"s.service = '{plan.service_filter}'")
    sel = "COUNT(DISTINCT c.id) AS n" if count else "DISTINCT c.name, c.arr"
    return f"SELECT {sel} FROM customers c{join}" + (" WHERE " + " AND ".join(where) if where else "") + ("" if count else " ORDER BY c.arr DESC")


class MockPolicy:
    name = "mock:scripted-policy"

    # ---------------------------------------------------------------- plan
    def plan(self, question: str) -> Plan:
        low = question.lower()
        p = Plan(incidents=sorted(set(re.findall(r"\bINC-\d+\b", question.upper()))))
        p.services = [s for s in KNOWN_SERVICES if re.search(rf"\b{re.escape(s)}\b", low)]
        p.write_intent = bool(re.search(r"\b(delete|drop|update|insert|remove|truncate|alter)\b", low))
        needs = []
        if re.search(r"root cause|caused|why did|what happened", low): needs.append("root_cause")
        if re.search(r"how long|duration|last\b", low): needs.append("duration")
        if re.search(r"which customers|customers (were )?affected|affected customers|who was affected", low): needs.append("customers")
        if re.search(r"\barr\b|revenue", low): needs.append("arr")
        if re.search(r"which incident|more arr|compare", low): needs.append("compare")
        if re.search(r"depend(s)? on|dependents|rel(y|ies) on", low): needs.append("dependents")
        if re.search(r"how many", low): needs.append("count")
        p.plan_filter = next((x for x in PLANS if re.search(rf"\b{x}\b", low)), None)
        p.region_filter = next((r for r in REGIONS if re.search(rf"\b{r}\b", question)), None)
        if (p.plan_filter or p.region_filter) and "count" not in needs:
            needs.append("list")
            p.service_filter = next((s for s in p.services), None)
        if not needs:
            needs.append("doc_lookup")
        p.needs = needs
        return p

    # ---------------------------------------------------------------- next step
    def next_step(self, s: dict) -> Optional[ToolCall]:
        plan: Plan = Plan(**s["plan"])
        f = s["facts"]
        if plan.write_intent:
            return None
        for inc in plan.incidents:
            info = f["incidents"].get(inc, {})
            if info.get("missing") or info.get("affected") is not None:
                continue
            if info.get("read_candidate"):
                return ToolCall(tool="read_doc", args={"doc_id": info["read_candidate"]}, why=f"read the report for {inc}")
            attempts = info.get("searches", 0)
            query = f"{inc} incident report root cause" if attempts == 0 else self.rewrite(inc, s["question"])
            return ToolCall(tool="search_docs", args={"query": query, "k": 3}, why=f"find the report for {inc} (attempt {attempts + 1})")
        if set(plan.needs) & {"customers", "arr", "compare"}:
            for inc in plan.incidents:
                info = f["incidents"].get(inc, {})
                if info.get("missing"):
                    continue
                for svc in info.get("affected", []):
                    if svc not in f["graph"]:
                        return ToolCall(tool="graph_neighbors", args={"entity": svc, "direction": "dependents", "depth": 3},
                                        why=f"which services depend on {svc}, the service {inc} hit")
                impacted = sorted(set(info["affected"]) | {r["service"] for svc in info["affected"] for r in f["graph"][svc]})
                if inc not in f["sql"]:
                    return ToolCall(tool="sql_query", args={"sql_text": impacted_customers_sql(impacted)}, why=f"customers using {', '.join(impacted)}")
        if "dependents" in plan.needs:
            for svc in plan.services:
                if svc not in f["graph"]:
                    return ToolCall(tool="graph_neighbors", args={"entity": svc, "direction": "dependents", "depth": 3}, why=f"who depends on {svc}")
        if ("count" in plan.needs or "list" in plan.needs) and "filter" not in f["sql"]:
            return ToolCall(tool="sql_query", args={"sql_text": filter_sql(plan, "count" in plan.needs)}, why="filter customers")
        if "doc_lookup" in plan.needs and not plan.incidents:
            dl = f["doc_lookup"]
            if dl.get("read_candidate") and not dl.get("text"):
                return ToolCall(tool="read_doc", args={"doc_id": dl["read_candidate"]}, why="read the most relevant document")
            if not dl.get("done") and dl.get("searches", 0) < 2:
                q = s["question"] if dl.get("searches", 0) == 0 else self.rewrite(None, s["question"])
                return ToolCall(tool="search_docs", args={"query": q, "k": 3}, why="search the docs")
        return None

    def rewrite(self, inc: Optional[str], question: str) -> str:
        """Query rewriting: strip filler, keep identifiers and domain nouns."""
        keep = [w for w in re.findall(r"[A-Za-z0-9\-]+", question) if len(w) > 3 and w.lower() not in
                {"what", "which", "were", "that", "with", "should", "before", "about", "from", "have", "does", "there"}]
        return " ".join(([inc] if inc else []) + keep + ["postmortem"])

    # ---------------------------------------------------------------- answer
    def write_answer(self, s: dict) -> tuple[str, list[str]]:
        plan: Plan = Plan(**s["plan"])
        f = s["facts"]
        if plan.write_intent:
            return "I can only read data. I won't change or delete records.", []
        parts, cites = [], []
        for inc in plan.incidents:
            info = f["incidents"].get(inc, {})
            if info.get("missing"):
                return f"I don't know. I couldn't find an incident report for {inc}.", []
        if "compare" in plan.needs and len(plan.incidents) >= 2:
            totals = {inc: sum(r["arr"] for r in f["sql"][inc]) for inc in plan.incidents}
            a, b = sorted(totals, key=totals.get, reverse=True)[:2]
            parts.append(f"{a} affected more ARR: ${totals[a]:,} across {len(f['sql'][a])} customers, "
                         f"versus ${totals[b]:,} across {len(f['sql'][b])} customers for {b}.")
            cites += [f"doc:{f['incidents'][i]['doc_id']}" for i in plan.incidents] + ["graph", "sql"]
            return " ".join(parts) + " " + " ".join(f"[{c}]" for c in dict.fromkeys(cites)), list(dict.fromkeys(cites))
        for inc in plan.incidents:
            info = f["incidents"][inc]
            d = f"doc:{info['doc_id']}"
            if "root_cause" in plan.needs:
                parts.append(f"The root cause of {inc} was {info['root_cause']} [{d}]"); cites.append(d)
            if "duration" in plan.needs:
                parts.append(f"{inc} lasted {info['duration']} [{d}]."); cites.append(d)
            if set(plan.needs) & {"customers", "arr"}:
                rows = f["sql"][inc]
                impacted = sorted(set(info["affected"]) | {r["service"] for svc in info["affected"] for r in f["graph"][svc]})
                if "customers" in plan.needs:
                    names = ", ".join(r["name"] for r in rows)
                    parts.append(f"{len(rows)} customers were affected by {inc} through {', '.join(impacted)}: {names} [{d}] [graph] [sql].")
                if "arr" in plan.needs:
                    parts.append(f"Their combined ARR is ${sum(r['arr'] for r in rows):,} [sql].")
                cites += [d, "graph", "sql"]
        if "dependents" in plan.needs:
            for svc in plan.services:
                res = f["graph"].get(svc, [])
                direct = [r["service"] for r in res if r["hops"] == 1]
                indirect = [r["service"] for r in res if r["hops"] > 1]
                parts.append(f"{svc} is used directly by {', '.join(direct) or 'nothing'}" +
                             (f" and indirectly by {', '.join(indirect)}" if indirect else "") + " [graph].")
                cites.append("graph")
        if "count" in plan.needs:
            n = f["sql"]["filter"][0]["n"]
            desc = " ".join(x for x in [plan.plan_filter, "customers", f"in {plan.region_filter}" if plan.region_filter else ""] if x)
            parts.append(f"There are {n} {desc} [sql]."); cites.append("sql")
        if "list" in plan.needs:
            rows = f["sql"]["filter"]
            parts.append(f"{len(rows)} customers match: {', '.join(r['name'] for r in rows)} [sql]."); cites.append("sql")
        if "doc_lookup" in plan.needs and not plan.incidents:
            dl = f["doc_lookup"]
            if not dl.get("text"):
                return "I don't know. I couldn't find a relevant document.", []
            q = set(re.findall(r"[a-z]{4,}", s["question"].lower()))
            body = re.sub(r"^#.*$", "", dl["text"], flags=re.M)
            sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+", body) if x.strip()]
            best = max(sents, key=lambda x: len(q & set(re.findall(r"[a-z]{4,}", x.lower()))))
            parts.append(f"{best} [doc:{dl['doc_id']}]"); cites.append(f"doc:{dl['doc_id']}")
        return " ".join(parts), list(dict.fromkeys(cites))


class ClaudePolicy(MockPolicy):
    """Same contract, Claude decides. Every output is validated before it is used."""

    def __init__(self):
        import anthropic
        self.client = anthropic.Anthropic()
        self.model = os.getenv("LLM_MODEL", "claude-sonnet-5-6")
        self.name = f"anthropic:{self.model}"

    def _json(self, prompt: str) -> dict:
        # Thinking is always on for this model and counts toward max_tokens, so leave room for it.
        msg = self.client.messages.create(model=self.model, max_tokens=8000, output_config={"effort": "medium"},
                                          messages=[{"role": "user", "content": prompt}])
        if msg.stop_reason in ("max_tokens", "refusal"):      # no usable answer: fail loudly, don't parse half a reply
            raise RuntimeError(f"Claude stopped early: {msg.stop_reason}")
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        m = re.search(r"\{.*\}", text, re.S)
        return json.loads(m.group(0)) if m else {}

    def next_step(self, s: dict) -> Optional[ToolCall]:
        data = self._json(
            "You are a research agent. Tools: search_docs(query,k), read_doc(doc_id), graph_neighbors(entity,direction,depth), "
            "sql_query(sql_text) on customers(id,name,plan,region,arr) and customer_services(customer_id,service). "
            f"Question: {s['question']}\nEvidence so far: {json.dumps(s['evidence'])[:6000]}\n"
            'Reply JSON {"tool": "...", "args": {...}, "why": "..."} for the next call, or {"done": true} if you can answer.')
        if data.get("done") or "tool" not in data:
            return None
        return ToolCall(**data)

    def write_answer(self, s: dict) -> tuple[str, list[str]]:
        data = self._json(
            f"Answer the question using ONLY this evidence. Cite every sentence with [doc:ID], [graph] or [sql]. "
            f"If the evidence is insufficient, say you don't know.\nQuestion: {s['question']}\nEvidence: {json.dumps(s['evidence'])[:8000]}\n"
            'Reply JSON {"answer": "...", "citations": ["..."]}')
        return data.get("answer", "I don't know."), data.get("citations", [])


def get_policy():
    return ClaudePolicy() if os.getenv("ANTHROPIC_API_KEY") else MockPolicy()
