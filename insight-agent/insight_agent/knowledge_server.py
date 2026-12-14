"""MCP server exposing the knowledge sources as five tools.

    python insight_agent/knowledge_server.py        # stdio; any MCP client can connect

Tools: search_docs, read_doc, graph_neighbors, sql_schema, sql_query (read-only).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # allow running as a script

from mcp.server.mcpserver import MCPServer  # noqa: E402

from insight_agent.knowledge import SCHEMA, DocIndex, ReadOnlySQL, ServiceGraph, SqlRejected  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
mcp = MCPServer("company-knowledge", instructions="Search incident reports and docs, traverse the service graph, and run read-only SQL on customers.")
_docs = DocIndex()
_graph = ServiceGraph()
_sql: ReadOnlySQL | None = None


def sql() -> ReadOnlySQL:
    global _sql
    if _sql is None:
        _sql = ReadOnlySQL(Path(os.getenv("KNOWLEDGE_DB", ROOT / ".state" / "company.db")))
    return _sql


@mcp.tool()
def search_docs(query: str, k: int = 3) -> dict:
    """Hybrid search over incident reports, architecture docs and runbooks. Returns doc ids, titles and query coverage."""
    return {"hits": _docs.search(query, k)}


@mcp.tool()
def read_doc(doc_id: str) -> dict:
    """Return the full text of one document."""
    return _docs.read(doc_id)


@mcp.tool()
def graph_neighbors(entity: str, direction: str = "dependents", depth: int = 3) -> dict:
    """Traverse the service dependency graph. direction: 'dependents' (who relies on entity) or 'dependencies'."""
    return _graph.neighbors(entity, direction, depth)


@mcp.tool()
def sql_schema() -> dict:
    """Tables and columns the agent may query."""
    return {"tables": SCHEMA}


@mcp.tool()
def sql_query(sql_text: str) -> dict:
    """Run ONE read-only SELECT on customers / customer_services. Writes and other tables are refused."""
    try:
        return {"ok": True, **sql().query(sql_text)}
    except SqlRejected as e:
        return {"ok": False, "error": str(e)}


if __name__ == "__main__":
    mcp.run()
