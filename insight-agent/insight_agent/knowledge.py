"""The three knowledge sources, as plain Python. `knowledge_server.py` exposes them over MCP.

* Documents  -> hybrid search (BM25 + TF-IDF vectors, fused with reciprocal rank fusion)
* Graph      -> service dependency graph (GraphRAG-lite): who depends on what, transitively
* SQL        -> customer database in SQLite, opened READ-ONLY with an authorizer that only
                allows SELECT on two tables. Model-written SQL is untrusted output (OWASP LLM10).
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter, deque
from pathlib import Path

import numpy as np

DATA = Path(__file__).resolve().parent.parent / "data"
STOP = set("a an and are as at be by for from has have how in is it its of on or the to was were what when which who why with did does do".split())


def terms(text: str) -> list[str]:
    out = []
    for t in re.findall(r"[a-z0-9][a-z0-9\-]*", text.lower()):
        if t in STOP:
            continue
        out.append(t[:-1] if t.endswith("s") and len(t) > 3 and not t.endswith("ss") else t)
    return out


# ---------------------------------------------------------------- documents
class DocIndex:
    def __init__(self, folder: Path = DATA / "docs"):
        self.docs = {p.stem: p.read_text() for p in sorted(folder.glob("*.md"))}
        self.ids = list(self.docs)
        toks = [terms(self.docs[i]) for i in self.ids]
        df = Counter(t for d in toks for t in set(d))
        n = len(toks)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.tf, self.lens = [Counter(d) for d in toks], [len(d) for d in toks]
        self.avg = sum(self.lens) / n
        self.vocab = {t: i for i, t in enumerate(sorted(df))}
        self.vidf = np.array([math.log((1 + n) / (1 + df[t])) + 1 for t in sorted(df)])
        self.mat = np.vstack([self._vec(d) for d in toks])

    def _vec(self, toks: list[str]) -> np.ndarray:
        v = np.zeros(len(self.vocab))
        for t, c in Counter(toks).items():
            if t in self.vocab:
                v[self.vocab[t]] = c
        v *= self.vidf
        n = np.linalg.norm(v)
        return v / n if n else v

    def search(self, query: str, k: int = 3) -> list[dict]:
        q = terms(query)
        bm = []
        for tf, ln in zip(self.tf, self.lens, strict=False):
            s = sum(self.idf.get(t, 0) * tf[t] * 2.5 / (tf[t] + 1.5 * (0.25 + 0.75 * ln / self.avg)) for t in q if t in tf)
            bm.append(s)
        dense = self.mat @ self._vec(q)
        fused: Counter = Counter()
        for ranking in (np.argsort(-np.array(bm)), np.argsort(-dense)):
            for r, i in enumerate(ranking):
                fused[i] += 1 / (60 + r + 1)
        qs = set(q)
        hits = []
        for i, _ in fused.most_common(k):
            doc_terms = set(terms(self.docs[self.ids[i]]))
            coverage = len(qs & doc_terms) / len(qs) if qs else 0.0
            first = self.docs[self.ids[i]].splitlines()[0].lstrip("# ")
            hits.append({"doc_id": self.ids[i], "title": first, "coverage": round(coverage, 2)})
        return hits

    def read(self, doc_id: str) -> dict:
        text = self.docs.get(doc_id)
        return {"found": text is not None, "doc_id": doc_id, "text": text or ""}


# ---------------------------------------------------------------- graph
class ServiceGraph:
    def __init__(self, path: Path = DATA / "graph.json"):
        g = json.loads(path.read_text())
        self.nodes = g["nodes"]
        self.edges = g["edges"]

    def neighbors(self, entity: str, direction: str = "dependents", depth: int = 3) -> dict:
        """dependents: who (transitively) depends on `entity`. dependencies: what `entity` depends on."""
        if entity not in self.nodes:
            return {"found": False, "entity": entity, "results": []}
        seen, queue, out = {entity}, deque([(entity, 0)]), []
        while queue:
            node, d = queue.popleft()
            if d >= depth:
                continue
            for a, _, b in self.edges:
                nxt = a if direction == "dependents" and b == node else b if direction == "dependencies" and a == node else None
                if nxt and nxt not in seen:
                    seen.add(nxt)
                    out.append({"service": nxt, "hops": d + 1, "via": node})
                    queue.append((nxt, d + 1))
        return {"found": True, "entity": entity, "direction": direction, "results": out}


# ---------------------------------------------------------------- SQL
ALLOWED_TABLES = {"customers", "customer_services"}
SCHEMA = {"customers": ["id", "name", "plan", "region", "arr"], "customer_services": ["customer_id", "service"]}


class SqlRejected(Exception):
    pass


def build_db(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT, plan TEXT, region TEXT, arr INTEGER)")
    con.execute("CREATE TABLE customer_services (customer_id INTEGER, service TEXT)")
    for c in json.loads((DATA / "customers.json").read_text())["customers"]:
        con.execute("INSERT INTO customers VALUES (?,?,?,?,?)", (c["id"], c["name"], c["plan"], c["region"], c["arr"]))
        con.executemany("INSERT INTO customer_services VALUES (?,?)", [(c["id"], s) for s in c["services"]])
    con.commit()
    con.close()


class ReadOnlySQL:
    def __init__(self, path: Path):
        if not path.exists():
            build_db(path)
        self.con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self.con.set_authorizer(self._authorize)

    @staticmethod
    def _authorize(action, arg1, arg2, dbname, source):
        if action == sqlite3.SQLITE_SELECT or action == sqlite3.SQLITE_FUNCTION:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            return sqlite3.SQLITE_OK if arg1 in ALLOWED_TABLES else sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_DENY

    def query(self, sql: str, max_rows: int = 200) -> dict:
        s = sql.strip().rstrip(";")
        if ";" in s:
            raise SqlRejected("one statement only")
        if not re.match(r"(?is)^\s*(select|with)\b", s):
            raise SqlRejected("only SELECT queries are allowed")
        try:
            cur = self.con.execute(s)
        except sqlite3.DatabaseError as e:
            raise SqlRejected(f"query refused: {e}") from e
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r, strict=False)) for r in cur.fetchmany(max_rows)]
        return {"columns": cols, "rows": rows, "row_count": len(rows)}
