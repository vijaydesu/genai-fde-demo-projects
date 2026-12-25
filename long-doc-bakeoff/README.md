# Project 6 · Long-Doc Bake-off (embedding-free agentic retrieval)

> Part of [**GenAI FDE demo projects**](../README.md) · run everything below from this folder (`cd long-doc-bakeoff`) · CI: [`.github/workflows/long-doc-bakeoff.yml`](../.github/workflows/long-doc-bakeoff.yml) · 18 tests + eval gate, all offline, no API key needed

Four ways to find context in one long report, measured on the same 20 questions with the same
reader. Three are the usual retrievers: BM25 keyword search over pages, chunk-and-embed with
vectors, and hybrid search with reranking. The fourth uses no embeddings at all: an agent reads
the report's outline, searches for terms inside the right section, and reads line ranges through
an MCP server, the way a person flips through a filing.

It reproduces, on a small scale you can inspect line by line, the finding of the READ preprint
covered in The Batch (13 Nov 2026): on a 780-page financial report, embedding-free navigation and
plain BM25 both beat chunk-and-embed by a wide margin.

> "What were finance costs in FY2025?"
> → BM25 returns page 9, which starts below the table caption: **"231"**, no unit.
> → Chunk-and-embed returns a 10-line chunk without the header: **"231"**, column guessed.
> → The navigator searches "finance", reads 40 lines up from the hit, sees the caption
> and header: **"$231 million (p. 9)"** in 4 tool calls.

## Frameworks and technologies

Versions are the ones locked in `uv.lock` (December 2026).

| Layer | Technology | Used for |
|---|---|---|
| Runtime and tooling | **Python 3.14** · **uv 0.14** · **ruff 0.17** | isolated, reproducible environment |
| Tool protocol | **MCP Python SDK 2.4** (`MCPServer`, `Client`, stdio transport) | document server with `outline`, `search`, `read_lines` |
| Keyword search | **bm25s 0.3** | BM25 baseline over pages, and the keyword half of hybrid search |
| Vectors | **TF-IDF over words and word pairs (NumPy 2.5)**, cosine | chunk-and-embed baseline; swap in a real embedding model |
| Hybrid | **reciprocal rank fusion** + term-coverage rerank | hybrid baseline over the same chunks |
| Typed contracts | **Pydantic 2.14** (`Answer`) | one answer shape for every system |
| Model (optional) | **Claude via Anthropic SDK 2.25** (`ClaudeNavigator`, tool use) | Claude drives the same three MCP tools when `ANTHROPIC_API_KEY` is set |
| Evaluation | **pytest 9.2**, YAML golden set, exact **McNemar** test | 18 tests, leaderboard with significance, release gate |
| CI | **GitHub Actions** + `astral-sh/setup-uv` | lint, tests, bake-off gate, JSON report |

## Topics covered

* **Agentic retrieval without embeddings**: outline → search → read spans, with a step budget
* **Why chunking fails on long documents**: look-alike tables, units in captions, page breaks inside tables
* **BM25 as the baseline** every retrieval change must beat
* **Hybrid search and reranking** and where they do not help
* **MCP tool design**: small, read-only tools with size caps and scoped search
* **Tool allowlist and budget** in a gateway in front of the MCP client
* **Evals that compare systems fairly**: same questions, same reader, paired significance test
* **Cost and latency**: context tokens and tool calls per question next to accuracy

## Run it (no API key needed)

```bash
uv sync                     # own .venv, Python 3.14, locked deps
uv run python -m bakeoff.run "What were finance costs in FY2025?"        # all four systems, with traces
uv run python -m bakeoff.run --system navigator "How much was spent on the Riverside treatment plant upgrade in FY2025?"
uv run python -m bakeoff.run --system navigator --stdio "What is the coupon on the 2031 green bond?"   # server as a subprocess
uv run python bakeoff/doc_server.py                                      # the MCP server over stdio, for any MCP client
uv run pytest -q                                                         # 18 tests (incl. data-integrity checks)
uv run python -m evals.run_evals --gate                                  # leaderboard + release gate
```

Result with the offline reader:

| System | Accuracy | Right page | Context tokens / question | Tool calls (max) | p vs navigator |
|---|---|---|---|---|---|
| BM25 over pages | 65% | 65% | 1,031 | 0 | 0.016 |
| Chunk-and-embed | 45% | 40% | 518 | 0 | 0.001 |
| Hybrid + rerank | 45% | 40% | 517 | 0 | 0.001 |
| **Agentic navigator** | **100%** | **100%** | 535 | 7 | – |

The same ordering as the READ preprint (navigator ≥ BM25 > chunk-and-embed), but read it for the
mechanism, not the size of the gap: the report was built to contain the traps (see
[`data/README.md`](data/README.md)), the questions are few, and the reader is a deterministic stand-in.
On a real filing with a real model, expect a smaller gap and check significance before you pick a winner.

The shared reader (`bakeoff/reader.py`) is a deterministic stand-in for an LLM. It has the blind
spots an LLM has with cut context: without the table header it guesses the first column, without
the caption it cannot know the unit, and without the heading it cannot tell four look-alike tables
apart. Everything else (MCP server, BM25, vectors, fusion, navigator loop, gateway, evals) runs for real.

## Environment (uv)

Each project is its own uv project with its own virtual environment (`.venv/`), pinned Python
(`.python-version` → 3.14) and a lockfile (`uv.lock`), so projects never share or fight over packages.

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh   # once; or: brew install uv / pipx install uv
uv sync                                          # creates .venv, installs Python 3.14 if missing, installs locked deps + dev group
uv sync --extra llm                              # add the Anthropic SDK (only needed with an API key)
uv run ruff check .                              # lint
uv lock --upgrade && uv sync                     # move every dependency to its newest release
```

## Use a real model

```bash
export ANTHROPIC_API_KEY=...
export LLM_MODEL=claude-sonnet-5-6   # optional; try a fast model here and compare cost per correct answer
uv sync --extra llm
uv run python -m bakeoff.run --system claude "What is the coupon on the 2031 green bond?"
```

## Test data

All data ships in `data/` and is described in [`data/README.md`](data/README.md). `tests/test_data.py` fails the build if the data and the golden set drift apart.

## Layout

| Path | What it does |
|---|---|
| `data/report.md` | Fictional 10-page utility annual report with page markers |
| `bakeoff/doc.py` | Numbered lines, pages and the heading outline |
| `bakeoff/doc_server.py` | MCP server: `outline`, `search(term, start, end)`, `read_lines(start, end)` (60-line cap) |
| `bakeoff/retrievers.py` | `BM25Pages`, `ChunkEmbed`, `HybridRerank` |
| `bakeoff/navigator.py` | Embedding-free navigator loop and the allowlisted, budgeted `Gateway` |
| `bakeoff/reader.py` | Shared reader: row and column choice, units, citations, abstention |
| `bakeoff/llm.py` | `ClaudeNavigator`: Claude chooses every tool call |
| `bakeoff/systems.py` | The four contestants behind one `ask()` interface |
| `evals/golden.yaml` | 20 questions: lookup, units, far-from-header, prose, abstain |
| `evals/run_evals.py` | Leaderboard, exact McNemar test, release gate, optional JSON report |
| `tests/test_claude_adapter.py` | The Claude adapter against a fake SDK: room for thinking, text read by block type, truncated replies refused |

## Exercises

1. Replace `TfidfEmbedder` with a real embedding model. Does chunk-and-embed close the gap?
2. Add "parent page" expansion to the chunk retrievers (return the whole page around a hit) and rerun.
3. Run `ClaudeNavigator` on all 20 questions and log tool calls, tokens and cost per correct answer.
4. Swap in a real long filing (convert a PDF with page markers), write 30 questions, and check significance before you call a winner.
5. Put the document server behind an MCP gateway with per-agent identity and an allowlist, as in Part 3's Agent Control Tower outline.
