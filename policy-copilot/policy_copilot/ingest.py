"""Ingestion: Markdown policies -> section-level chunks with access metadata.

Real projects ingest PDFs, SharePoint, Confluence and tickets. The shape of the output is
what matters: every chunk carries an id you can cite, the text, and who may see it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "policies"


@dataclass
class Chunk:
    id: str  # "<doc-slug>#<section-slug>", used as the citation
    doc_id: str
    title: str
    section: str
    text: str
    access: list[str] = field(default_factory=lambda: ["all"])

    def visible_to(self, role: str) -> bool:
        return "all" in self.access or role in self.access


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def parse_markdown(path: Path) -> tuple[dict, str]:
    raw = path.read_text(encoding="utf-8")
    meta: dict = {}
    if raw.startswith("---"):
        _, fm, body = raw.split("---", 2)
        meta = yaml.safe_load(fm) or {}
    else:
        body = raw
    return meta, body


def chunk_document(path: Path) -> list[Chunk]:
    meta, body = parse_markdown(path)
    doc_id = path.stem
    title = meta.get("title", doc_id)
    access = [str(a) for a in meta.get("access", ["all"])]
    chunks: list[Chunk] = []
    for block in re.split(r"^## ", body, flags=re.M):
        block = block.strip()
        if not block:
            continue
        heading, _, text = block.partition("\n")
        text = " ".join(text.split())
        if not text:
            continue
        chunks.append(
            Chunk(
                id=f"{doc_id}#{slugify(heading)}",
                doc_id=doc_id,
                title=title,
                section=heading.strip(),
                text=f"{title} - {heading.strip()}. {text}",
                access=access,
            )
        )
    return chunks


def load_corpus(data_dir: Path = DATA_DIR) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(data_dir.glob("*.md")):
        chunks.extend(chunk_document(path))
    return chunks
