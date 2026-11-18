"""Deterministic fakes for RAG tests (no OpenAI, no torch)."""

import hashlib
from collections.abc import Sequence
from pathlib import Path

import pymupdf

from app.rag.store import tokenize


class HashEmbedder:
    """Bag-of-words hashing embedder: texts sharing words have high cosine similarity."""

    dimensions = 64

    def __init__(self) -> None:
        self.calls = 0

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        out = []
        for t in texts:
            v = [0.0] * self.dimensions
            for w in tokenize(t):
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dimensions] += 1.0
            out.append(v)
        return out


class ReverseReranker:
    """Scores passages so that the RRF order is reversed (proves reranking is applied)."""

    async def score(self, query: str, passages: Sequence[str]) -> list[float]:
        return [float(i) for i in range(len(passages))]


def make_pdf(path: Path, pages: list[str], table_on_page: int | None = None) -> Path:
    doc = pymupdf.open()
    for i, text in enumerate(pages, start=1):
        page = doc.new_page()
        box = pymupdf.Rect(40, 40, 570, 430 if table_on_page == i else 800)
        rc = page.insert_textbox(box, text, fontsize=6)
        assert rc >= 0, f"test text overflows page {i} by {-rc:.0f}pt"
        if table_on_page == i:
            x0, y0, cw, rh = 60, 450, 150, 22
            cells = [
                ["Metric", "Q2 FY27", "Q1 FY27"],
                ["Revenue", "73188", "72275"],
                ["Net profit", "13884", "13349"],
            ]
            for r, row in enumerate(cells):
                for c, val in enumerate(row):
                    rect = pymupdf.Rect(
                        x0 + c * cw, y0 + r * rh, x0 + (c + 1) * cw, y0 + (r + 1) * rh
                    )
                    page.draw_rect(rect, color=(0, 0, 0), width=0.8)
                    page.insert_text((rect.x0 + 4, rect.y1 - 7), val, fontsize=9)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    doc.close()
    return path


class _FakeCrossEncoder:
    def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
        import time

        if pairs and pairs[0][0] == "slow":
            time.sleep(1.5)
        return [float(len(p)) for _, p in pairs]


def fake_cross_encoder(_name: str) -> _FakeCrossEncoder:
    """Picklable factory for ProcessReranker tests (runs in the worker process)."""
    return _FakeCrossEncoder()
