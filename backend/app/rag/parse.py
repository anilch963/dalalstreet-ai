"""PDF parsing (PyMuPDF) + table-aware chunking.

Text outside detected tables is chunked to ~`max_tokens` with `overlap` tokens of
carry-over; each table becomes its own chunk (kept whole) rendered as Markdown.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import pymupdf
import tiktoken

from app.rag.types import ChunkIn

MAX_TABLE_TOKENS = 3000  # tables are kept whole, but absurdly large ones are truncated


@lru_cache
def _enc() -> tiktoken.Encoding:
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    return len(_enc().encode(text))


@dataclass
class PageContent:
    page: int  # 1-based
    text: str
    tables: list[str] = field(default_factory=list)  # markdown


def _table_markdown(rows: list[list[str | None]]) -> str:
    clean = [[" ".join((c or "").split()) for c in r] for r in rows if any(c for c in r)]
    if not clean:
        return ""
    width = max(len(r) for r in clean)
    clean = [r + [""] * (width - len(r)) for r in clean]
    header, *body = clean
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(r) + " |" for r in body]
    return "\n".join(lines)


def parse_pdf(path: str | Path) -> list[PageContent]:
    pages: list[PageContent] = []
    with pymupdf.open(path) as doc:
        for i, page in enumerate(doc, start=1):
            tables, boxes = [], []
            try:
                for t in page.find_tables().tables:
                    md = _table_markdown(t.extract())
                    if md:
                        tables.append(md)
                        boxes.append(pymupdf.Rect(t.bbox))
            except Exception:  # noqa: BLE001 - table detection is best-effort
                tables, boxes = [], []
            blocks = page.get_text("blocks")
            text_parts = [
                b[4]
                for b in sorted(blocks, key=lambda b: (b[1], b[0]))
                if b[6] == 0 and not any(pymupdf.Rect(b[:4]).intersects(bx) for bx in boxes)
            ]
            text = "\n".join(" ".join(p.split()) for p in text_parts if p.strip())
            pages.append(PageContent(page=i, text=text, tables=tables))
    return pages


def chunk_pages(
    pages: Iterable[PageContent], max_tokens: int = 800, overlap: int = 100
) -> list[ChunkIn]:
    enc = _enc()
    chunks: list[ChunkIn] = []
    buf: list[int] = []  # token ids of the current text chunk
    buf_pages: list[int] = []  # page of each token (exact page ranges across overlap)
    fresh = 0  # tokens added since the last flush (excludes carried-over overlap)

    def flush() -> None:
        nonlocal buf, buf_pages, fresh
        text = enc.decode(buf).strip()
        if text and fresh:
            chunks.append(
                ChunkIn(
                    content=text,
                    page_start=buf_pages[0],
                    page_end=buf_pages[-1],
                    token_count=len(buf),
                )
            )
        keep = min(overlap, len(buf))
        buf, buf_pages, fresh = (buf[-keep:], buf_pages[-keep:], 0) if keep else ([], [], 0)

    for p in pages:
        for table in p.tables:
            toks = enc.encode(table)
            if len(toks) > MAX_TABLE_TOKENS:
                table = enc.decode(toks[:MAX_TABLE_TOKENS]) + "\n…(table truncated)"
                toks = toks[:MAX_TABLE_TOKENS]
            chunks.append(
                ChunkIn(
                    content=table,
                    page_start=p.page,
                    page_end=p.page,
                    is_table=True,
                    token_count=len(toks),
                )
            )
        for para in p.text.split("\n"):
            if not para.strip():
                continue
            toks = enc.encode(para + "\n")
            while toks:
                room = max_tokens - len(buf)
                take, toks = toks[:room], toks[room:]
                buf.extend(take)
                buf_pages.extend([p.page] * len(take))
                fresh += len(take)
                if len(buf) >= max_tokens:
                    flush()
    if fresh:
        flush()
    return chunks
