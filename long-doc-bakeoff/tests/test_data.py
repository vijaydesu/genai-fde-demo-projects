"""The golden set must agree with the report. Changing data/report.md without updating
evals/golden.yaml (or the reverse) fails here."""
from pathlib import Path

import yaml

from bakeoff.doc import load
from bakeoff.reader import cells

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = yaml.safe_load((ROOT / "evals" / "golden.yaml").read_text())
DOC = load()


def table_cell(table: str, row: str, col: str) -> tuple[str, int]:
    start = next(i for i, line in enumerate(DOC.lines, 1) if line.startswith(f"**{table} "))
    header = None
    for n in range(start, len(DOC) + 1):
        line = DOC.line(n)
        if line.startswith("| Line item"):
            header = cells(line)[1:]
        elif line.startswith("| ") and cells(line)[0] == row:
            return cells(line)[1:][header.index(col)], DOC.page(n)
    raise AssertionError(f"{row!r} not in {table}")


def test_golden_set_shape():
    qs = GOLDEN["questions"]
    assert len(qs) == 20 and len({q["id"] for q in qs}) == 20
    assert {q["kind"] for q in qs} == {"lookup", "units", "far", "prose", "abstain"}


def test_every_expected_answer_is_rederived_from_the_report():
    for q in GOLDEN["questions"]:
        src = q.get("source")
        if not src:
            continue
        if "table" in src:
            value, page = table_cell(src["table"], src["row"], src["col"])
        else:
            n = next(i for i, line in enumerate(DOC.lines, 1) if src["line_contains"] in line)
            value, page = src["value"], DOC.page(n)
            assert value in DOC.line(n), q["id"]
        assert any(value in m for m in q["must_include"]), q["id"]
        assert page == q["page"], q["id"]


def test_abstain_cases_are_really_absent():
    headers = {c for line in DOC.lines if line.startswith("| Line item") for c in cells(line)}
    for q in GOLDEN["questions"]:
        if q.get("abstain"):
            assert "FY2021" in q["q"] and "FY2021" not in headers


def test_report_has_the_traps_the_bakeoff_relies_on():
    labels = [[cells(line)[0] for line in DOC.lines[DOC.lines.index(f"**Table 3.{i} — {s} segment results**"):][:20] if line.startswith("| ") and not line.startswith("| Line item")]
              for i, s in enumerate(["Water", "Power", "Gas", "Telecom"], 1)]
    assert labels[0] == labels[1] == labels[2] == labels[3]          # identical row labels in four tables
    assert len({p for p, _, _ in DOC.pages()}) >= 10
    crossing = [t for t in ("**Table 3.2", "**Table 3.4", "**Table 4.1")
                if DOC.page(next(i for i, line in enumerate(DOC.lines, 1) if line.startswith(t))) !=
                DOC.page(next(i for i, line in enumerate(DOC.lines, 1) if line.startswith(t)) + 16)]
    assert len(crossing) == 3                                         # tables that cross a page break
