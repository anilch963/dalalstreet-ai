"""Filings ingestion: sources -> (download) -> parse -> chunk -> embed -> store.

Sources:
  * ManifestSource (default): data/filings/manifest.yaml entries with `path` or `url`.
  * ExchangeAnnouncementsSource: optional adapter for BSE/NSE corporate announcements —
    deliberately not implemented in the dev build (exchanges restrict automated access;
    plug in a licensed feed or broker API here).
"""

import asyncio
import hashlib
import logging
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Protocol

import httpx
import yaml
from pydantic import BaseModel

from app.providers.base import normalize_symbol
from app.rag.embeddings import Embedder
from app.rag.parse import chunk_pages, parse_pdf
from app.rag.store import FilingsStore
from app.rag.types import DocType, DocumentMeta

logger = logging.getLogger(__name__)


class ManifestEntry(BaseModel):
    symbol: str
    doc_type: DocType = "other"
    title: str
    fiscal_year: int | None = None
    quarter: int | None = None
    path: str | None = None  # relative to the filings dir, or absolute
    url: str | None = None


class SourceDoc(BaseModel):
    entry: ManifestEntry
    local_path: Path


class FilingsSource(Protocol):
    def documents(self) -> AsyncIterator[SourceDoc]: ...


def load_manifest(path: Path) -> list[ManifestEntry]:
    if not path.exists():
        return []
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [ManifestEntry.model_validate(d) for d in raw.get("documents") or []]


class ManifestSource:
    def __init__(
        self, filings_dir: Path, client: httpx.AsyncClient, manifest: Path | None = None
    ) -> None:
        self.dir = filings_dir
        self.client = client
        self.manifest = manifest or filings_dir / "manifest.yaml"

    async def _download(self, e: ManifestEntry) -> Path:
        assert e.url
        target = (
            self.dir
            / normalize_symbol(e.symbol)
            / (hashlib.sha1(e.url.encode()).hexdigest()[:16] + ".pdf")
        )
        if target.exists():
            return target
        resp = await self.client.get(e.url)
        resp.raise_for_status()
        if not resp.content.startswith(b"%PDF"):
            raise ValueError(f"{e.url} did not return a PDF")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(resp.content)
        return target

    async def documents(self) -> AsyncIterator[SourceDoc]:
        for e in load_manifest(self.manifest):
            try:
                if e.path:
                    p = Path(e.path)
                    path = p if p.is_absolute() else self.dir / p
                elif e.url:
                    path = await self._download(e)
                else:
                    logger.warning("manifest entry without path/url", extra={"title": e.title})
                    continue
            except (httpx.HTTPError, ValueError, OSError) as exc:
                logger.warning("filing fetch failed", extra={"title": e.title, "error": repr(exc)})
                continue
            if not path.exists():
                logger.warning("filing not found", extra={"path": str(path)})
                continue
            yield SourceDoc(entry=e, local_path=path)


class ExchangeAnnouncementsSource:
    """Optional adapter: poll BSE/NSE corporate announcements for new filings."""

    async def documents(self) -> AsyncIterator[SourceDoc]:  # pragma: no cover - stub
        raise NotImplementedError(
            "Exchange polling is an optional adapter; use the manifest or a licensed feed."
        )
        yield  # noqa: B901 - makes this an async generator


class IngestStats(BaseModel):
    seen: int = 0
    ingested: int = 0
    skipped_existing: int = 0
    failed: dict[str, str] = {}
    chunks: int = 0


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


async def ingest_document(
    doc: SourceDoc,
    store: FilingsStore,
    embedder: Embedder,
    chunk_tokens: int = 800,
    overlap: int = 100,
) -> tuple[int | None, int]:
    """Returns (document_id or None if it already existed, chunk count)."""
    sha = await asyncio.to_thread(sha256_file, doc.local_path)
    if await store.find_by_sha(sha) is not None:
        return None, 0
    pages = await asyncio.to_thread(parse_pdf, doc.local_path)
    chunks = chunk_pages(pages, chunk_tokens, overlap)
    if not chunks:
        raise ValueError("no extractable text (scanned PDF? OCR is not enabled)")
    embeddings = await embedder.embed([c.content for c in chunks])
    e = doc.entry
    meta = DocumentMeta(
        symbol=normalize_symbol(e.symbol),
        doc_type=e.doc_type,
        title=e.title,
        fiscal_year=e.fiscal_year,
        quarter=e.quarter,
        source_url=e.url,
        local_path=str(doc.local_path),
        sha256=sha,
        pages=len(pages),
    )
    return await store.add_document(meta, chunks, embeddings), len(chunks)


async def ingest_all(
    source: FilingsSource,
    store: FilingsStore,
    embedder: Embedder,
    chunk_tokens: int = 800,
    overlap: int = 100,
) -> IngestStats:
    stats = IngestStats()
    async for doc in source.documents():
        stats.seen += 1
        try:
            doc_id, n = await ingest_document(doc, store, embedder, chunk_tokens, overlap)
        except Exception as exc:  # noqa: BLE001 - one bad PDF must not stop the batch
            stats.failed[doc.entry.title] = repr(exc)
            logger.warning(
                "filing ingest failed", extra={"title": doc.entry.title, "error": repr(exc)}
            )
            continue
        if doc_id is None:
            stats.skipped_existing += 1
        else:
            stats.ingested += 1
            stats.chunks += n
    logger.info("filings ingested", extra=stats.model_dump())
    return stats
