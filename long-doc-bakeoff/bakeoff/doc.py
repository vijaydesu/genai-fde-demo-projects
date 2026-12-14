"""The long document: numbered lines, page numbers and a heading outline.

Every retriever and the navigator read the same `Document`, so differences in the
bake-off come only from how each system finds context, never from what is in the file.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "report.md"
PAGE_RE = re.compile(r"<!-- page (\d+) -->")


@dataclass(frozen=True)
class Heading:
    level: int
    title: str
    start: int  # first line (1-based, inclusive)
    end: int    # last line of the section (inclusive)


class Document:
    def __init__(self, path: Path = DATA):
        self.path = path
        self.lines: list[str] = path.read_text(encoding="utf-8").splitlines()
        self.page_of: list[int] = []
        page = 1
        for line in self.lines:
            m = PAGE_RE.match(line)
            if m:
                page = int(m.group(1))
            self.page_of.append(page)
        self.outline = self._outline()

    def __len__(self) -> int:
        return len(self.lines)

    def line(self, n: int) -> str:
        return self.lines[n - 1]

    def page(self, n: int) -> int:
        return self.page_of[n - 1]

    def _outline(self) -> list[Heading]:
        raw = [(i + 1, len(m.group(1)), m.group(2).strip())
               for i, line in enumerate(self.lines) if (m := re.match(r"^(#{2,3}) (.+)$", line))]
        out = []
        for j, (start, level, title) in enumerate(raw):
            end = len(self.lines)
            for start2, level2, _ in raw[j + 1:]:
                if level2 <= level:
                    end = start2 - 1
                    break
            out.append(Heading(level, title, start, end))
        return out

    def section_of(self, n: int) -> Heading | None:
        """Deepest heading whose range contains line n."""
        best = None
        for h in self.outline:
            if h.start <= n <= h.end and (best is None or h.level >= best.level):
                best = h
        return best

    def pages(self) -> list[tuple[int, int, int]]:
        """(page, first line, last line) for every page."""
        out, start = [], 1
        for n in range(2, len(self.lines) + 2):
            if n > len(self.lines) or self.page(n) != self.page(start):
                out.append((self.page(start), start, n - 1))
                start = n
        return out


@lru_cache(maxsize=1)
def load() -> Document:
    return Document()
