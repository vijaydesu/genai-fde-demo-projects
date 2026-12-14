"""The shared reader: turns retrieved context into a cited answer.

Every system in the bake-off hands its context (line spans, best first) to this same reader,
so the only variable is the retrieval. The reader is a deterministic stand-in for an LLM that
reads like a careful analyst would, with the same blind spots an LLM has when context is cut:

* it picks the table row whose label best matches the question, breaking ties with the nearest
  heading or caption it can SEE in the context;
* it maps the year to a column only if the table header is in the context, otherwise it guesses
  the first number in the row (the classic chunking failure);
* it attaches a unit only if the row label or a visible caption states one;
* it abstains when the question asks for a column the table does not have.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from pydantic import BaseModel

from .doc import Document
from .text import YEAR, terms, tokenize

ABSTAIN = "Not found in the report."
Span = tuple[int, int]


class Answer(BaseModel):
    text: str
    value: str | None = None
    unit: str | None = None
    page: int | None = None
    line: int | None = None
    abstained: bool = False
    note: str = ""


@dataclass
class Context:
    doc: Document
    spans: list[Span]                       # best first
    lines: list[tuple[int, int]] = field(default_factory=list)  # (rank, line no)

    def __post_init__(self):
        seen = set()
        for rank, (a, b) in enumerate(self.spans):
            for n in range(max(1, a), min(len(self.doc), b) + 1):
                if n not in seen:
                    seen.add(n)
                    self.lines.append((rank, n))

    def visible(self, n: int) -> bool:
        return any(a <= n <= b for a, b in self.spans)

    def span_of(self, n: int) -> Span:
        return next((a, b) for a, b in self.spans if a <= n <= b)

    def n_lines(self) -> int:
        return len(self.lines)

    def n_tokens(self) -> int:
        return sum(len(self.doc.line(n)) for _, n in self.lines) // 4


def cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def is_row(line: str) -> bool:
    return line.startswith("| ") and not line.startswith("| Line item") and not line.startswith("|---")


def _label_terms(label: str) -> set[str]:
    return set(terms(re.sub(r"\(.*?\)", " ", label)))


def _overlap(q: set[str], label: str) -> float:
    lt = _label_terms(label)
    return len(q & lt) / len(lt) if lt else 0.0


def _sentence_hits(q: set[str], line: str) -> int:
    toks = tokenize(line)
    return sum(1 for t in q if any(tok == t or (len(tok) >= 4 and len(t) >= 4 and (tok.startswith(t) or t.startswith(tok))) for tok in toks))


def _best_sentence(q: set[str], ctx: Context) -> tuple[int | None, int, float]:
    best, best_hits, best_sc = None, 0, 0.0
    for rank, n in ctx.lines:
        line = ctx.doc.line(n)
        if not re.search(r"\d", line) or line.startswith(("|", "<!--", "#", "**", "_")):
            continue
        hits = _sentence_hits(q, line)
        sc = hits / max(len(q), 1) - rank * 0.001
        if hits >= 2 and sc > best_sc:
            best, best_hits, best_sc = n, hits, sc
    return best, best_hits, best_sc


def _caption_hits(ctx: Context, n: int, q: set[str]) -> int:
    """Question terms found in the nearest heading or caption visible above line n."""
    a, _ = ctx.span_of(n)
    for m in range(n - 1, a - 1, -1):
        line = ctx.doc.line(m)
        if line.startswith("#") or line.startswith("**Table"):
            return len(q & set(terms(re.sub(r"\d+(\.\d+)*", " ", line))))
    return 0


def _header(ctx: Context, n: int) -> list[str] | None:
    a, _ = ctx.span_of(n)
    for m in range(n - 1, a - 1, -1):
        line = ctx.doc.line(m)
        if line.startswith("| Line item"):
            return cells(line)[1:]
        if not line.startswith(("|", "<!--")):   # a page break inside a table is not the end of it
            return None
    return None


def _caption_unit(ctx: Context, n: int) -> str | None:
    a, _ = ctx.span_of(n)
    for m in range(n - 1, max(a, n - 30) - 1, -1):
        line = ctx.doc.line(m)
        if line.startswith("_Amounts in USD millions"):
            return "USD millions"
        if line.startswith("_Amounts in USD thousands"):
            return "USD thousands"
        if line.startswith("**Table"):
            return None
    return None


def _fmt(value: str, label: str, col: str, cap_unit: str | None) -> tuple[str, str | None]:
    own = re.search(r"\(([^)]*)\)", label)
    col_unit = re.search(r"\(([^)]*)\)", col)
    unit = own.group(1) if own else (col_unit.group(1) if col_unit else None)
    if unit == "%":
        return f"{value}%", "%"
    if unit == "thousands":
        return f"{value} thousand", "thousand"
    if unit:
        return f"{value} {unit}", unit
    if cap_unit == "USD millions":
        return f"${value} million", "USD millions"
    if cap_unit == "USD thousands":
        return f"${value} thousand", "USD thousands"
    return value, None


def read(question: str, ctx: Context) -> Answer:
    q = set(terms(question))
    ym = YEAR.search(question)
    year = f"FY{ym.group(1)}" if ym else None

    # 1. best table row
    best, best_key = None, None
    for rank, n in ctx.lines:
        line = ctx.doc.line(n)
        if not is_row(line):
            continue
        score = _overlap(q, cells(line)[0])
        if score < 0.5:
            continue
        key = (round(score, 3), len(q & _label_terms(cells(line)[0])), _caption_hits(ctx, n, q), -rank, -n)
        if best_key is None or key > best_key:
            best, best_key = n, key
    sent, sent_hits, sent_sc = _best_sentence(q, ctx)
    if best is not None and sent is not None and sent_hits > len(q & _label_terms(cells(ctx.doc.line(best))[0])) + 1:
        best = None   # a sentence states the fact far better than any row label matches it
    if best is not None:
        row = cells(ctx.doc.line(best))
        label, values = row[0], row[1:]
        header = _header(ctx, best)
        note = ""
        if header is None:
            idx, col, note = 0, "", "table header not in context: guessed the first column"
        elif year and any(h.startswith("FY") for h in header):
            if year not in header:
                return Answer(text=ABSTAIN, abstained=True, note=f"{year} is not a column of this table")
            idx, col = header.index(year), year
        else:
            scores = [len(q & set(terms(h))) for h in header]
            idx = max(range(len(header)), key=lambda i: (scores[i], -i))
            col = header[idx]
        value = values[idx] if idx < len(values) else values[0]
        text_value, unit = _fmt(value, label, col, _caption_unit(ctx, best))
        where = f"{label}, {col}" if col else label
        page = ctx.doc.page(best)
        return Answer(text=f"{where}: {text_value} (p. {page})", value=value, unit=unit,
                      page=page, line=best, note=note)

    # 2. a sentence that states the fact
    if sent is not None and sent_sc >= 0.4:
        page = ctx.doc.page(sent)
        return Answer(text=f"{ctx.doc.line(sent).strip()} (p. {page})", page=page, line=sent)
    return Answer(text=ABSTAIN, abstained=True, note="no matching row or sentence in context")
