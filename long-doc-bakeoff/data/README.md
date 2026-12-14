# Test data · Long-Doc Bake-off

| File | Contents | Used by |
|---|---|---|
| `report.md` | Fictional *Harborview Utilities Group* annual report FY2025: 401 lines, 10 pages (`<!-- page N -->` markers every 40 lines), 8 sections, 10 tables | every system, every test |
| `../evals/golden.yaml` | 20 questions with expected values, pages and the table cell or sentence each answer comes from | `evals/run_evals.py`, `tests/test_data.py` |

The report is built to contain the traps that break chunk-and-embed retrieval on real filings:

* **Look-alike tables.** Four segment tables (3.1–3.4) share the same 12 row labels; only the section heading and caption say which segment a row belongs to.
* **Units far from numbers.** Units sit in a caption line (`Amounts in USD millions`) above the header; one table (4.1, capital projects) and the bond table (7.12) are in **thousands**.
* **Page breaks inside tables.** Tables 3.2, 3.4 and 4.1 cross a page break, so a page-level or chunk-level retriever can return rows without their header.
* **Prose facts.** Headcount and the dividend are stated only in the chair's letter.
* **Absent data.** No table has an FY2021 column, so q20 must abstain.

All companies, people and figures are invented. `tests/test_data.py` re-derives every expected value
and page from `report.md`, checks that the four segment tables really share row labels and that three
tables really cross a page break, so editing the data without updating the golden set fails the build.
