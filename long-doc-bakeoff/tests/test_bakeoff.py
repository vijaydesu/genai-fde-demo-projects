import asyncio

import pytest

from bakeoff import doc_server
from bakeoff.doc import load
from bakeoff.navigator import MAX_TOOL_CALLS, Gateway, navigate
from bakeoff.reader import ABSTAIN, Context, read
from bakeoff.retrievers import BM25Pages, ChunkEmbed, HybridRerank
from bakeoff.systems import connect
from evals.run_evals import evaluate, gate, mcnemar_p


def run(coro):
    return asyncio.run(coro)


def line_of(text: str) -> int:
    return next(i for i, line in enumerate(load().lines, 1) if line.startswith(text))


def test_outline_nests_segments_inside_section_3():
    doc = load()
    sec3 = next(h for h in doc.outline if h.title == "3. Segment results")
    segs = [h for h in doc.outline if h.title.endswith(" segment")]
    assert [h.title for h in segs] == ["3.1 Water segment", "3.2 Power segment", "3.3 Gas segment", "3.4 Telecom segment"]
    assert all(sec3.start < h.start and h.end <= sec3.end for h in segs)


def test_mcp_server_exposes_exactly_three_read_only_tools():
    async def go():
        async with connect() as c:
            return sorted(t.name for t in (await c.list_tools()).tools)
    assert run(go()) == ["outline", "read_lines", "search"]


def test_read_lines_is_capped_and_search_is_scoped():
    assert len(doc_server.read_lines(1, 500)["lines"]) == doc_server.MAX_READ
    gas = next(h for h in load().outline if h.title == "3.3 Gas segment")
    hits = doc_server.search("Operating profit", gas.start, gas.end)["hits"]
    assert len(hits) == 1 and gas.start <= hits[0]["line"] <= gas.end


def test_gateway_blocks_unknown_tools_and_enforces_budget():
    async def go():
        async with connect() as c:
            gw = Gateway(c, budget=1)
            with pytest.raises(PermissionError):
                await gw.call("delete_document")
            await gw.call("outline")
            with pytest.raises(RuntimeError):
                await gw.call("outline")
    run(go())


def test_navigator_reads_outline_first_and_stays_in_budget():
    async def go():
        async with connect() as c:
            gw = Gateway(c)
            return await navigate(gw, "What was the Power segment's operating profit in FY2024?"), gw.calls
    res, calls = run(go())
    assert calls[0]["tool"] == "outline" and len(calls) <= MAX_TOOL_CALLS
    assert "$651 million" in res.answer.text and res.answer.page == 4


def test_navigator_works_over_a_real_stdio_server():
    async def go():
        async with connect(stdio=True) as c:
            return await navigate(Gateway(c), "What is the coupon on the 2031 green bond?")
    assert "4.15%" in run(go()).answer.text


def test_reader_guesses_first_column_without_the_table_header():
    n = line_of("| Operating profit | 6")   # Power segment row, below a page break
    ans = read("What was the Power segment's operating profit in FY2024?", Context(load(), [(n, n)]))
    assert "guessed the first column" in ans.note and "$651" not in ans.text


def test_reader_drops_the_unit_when_the_caption_is_not_visible():
    n = line_of("| Riverside treatment plant upgrade")
    header = n - 1 - next(i for i in range(12) if load().line(n - 1 - i).startswith("| Line item"))
    ans = read("How much was spent on the Riverside treatment plant upgrade in FY2025?", Context(load(), [(header, n)]))
    assert ans.value == "12,480" and ans.unit is None and "thousand" not in ans.text


def test_reader_abstains_for_a_year_the_table_does_not_have():
    cap = line_of("**Table 3.4")
    ans = read("What was Telecom segment revenue in FY2021?", Context(load(), [(cap, cap + 20)]))
    assert ans.abstained and ans.text == ABSTAIN


def test_baselines_return_spans_inside_the_document():
    doc = load()
    for r in (BM25Pages(doc), ChunkEmbed(doc), HybridRerank(doc)):
        spans = r.retrieve("Scope 1 emissions")
        assert spans and all(1 <= a <= b <= len(doc) for a, b in spans)


def test_mcnemar_exact_test():
    assert mcnemar_p([True] * 10, [True] * 10) == 1.0
    assert mcnemar_p([True] * 8, [False] * 8) == pytest.approx(2 / 2 ** 8)


def test_gate_passes_and_navigator_beats_every_baseline():
    res = run(evaluate())
    assert gate(res) == []
    nav = res["board"]["agentic-navigator"]["accuracy"]
    assert all(nav >= m["accuracy"] for m in res["board"].values())
    assert res["board"]["bm25-pages"]["accuracy"] > res["board"]["chunk-embed"]["accuracy"]
