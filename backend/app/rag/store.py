"""Filings vector/keyword store.

`PgFilingsStore`  — production: pgvector HNSW (cosine) + Postgres full-text (ts_rank_cd).
`LocalFilingsStore` — dev/test without Postgres: same interface, JSON file + numpy cosine
                      + BM25. Selected with FILINGS_STORE=local.
"""

import asyncio
import json
import math
import re
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.filings import FilingChunk, FilingDocument
from app.rag.types import ChunkHit, ChunkIn, Document, DocumentMeta, SearchFilters


class FilingsStore(Protocol):
    async def find_by_sha(self, sha256: str) -> int | None: ...

    async def add_document(
        self, meta: DocumentMeta, chunks: Sequence[ChunkIn], embeddings: Sequence[Sequence[float]]
    ) -> int: ...

    async def vector_search(
        self, embedding: Sequence[float], filters: SearchFilters, k: int
    ) -> list[ChunkHit]: ...

    async def keyword_search(
        self, query: str, filters: SearchFilters, k: int
    ) -> list[ChunkHit]: ...

    async def get_document(self, doc_id: int) -> Document | None: ...

    async def document_chunks(self, doc_id: int, page: int | None = None) -> list[ChunkHit]: ...

    async def list_documents(self, symbol: str | None = None) -> list[Document]: ...


# --- Postgres ------------------------------------------------------------------------------


def _hit(c: FilingChunk, d: FilingDocument, score: float) -> ChunkHit:
    return ChunkHit(
        chunk_id=c.id,
        document_id=d.id,
        doc_title=d.title,
        symbol=d.symbol,
        doc_type=d.doc_type,
        fiscal_year=d.fiscal_year,
        quarter=d.quarter,
        page_start=c.page_start,
        page_end=c.page_end,
        is_table=c.is_table,
        content=c.content,
        source_url=d.source_url,
        score=round(float(score), 6),
    )


def _doc(d: FilingDocument, chunks: int = 0) -> Document:
    return Document(
        id=d.id,
        symbol=d.symbol,
        doc_type=d.doc_type,  # type: ignore[arg-type]
        title=d.title,
        fiscal_year=d.fiscal_year,
        quarter=d.quarter,
        source_url=d.source_url,
        local_path=d.local_path,
        sha256=d.sha256,
        pages=d.pages,
        chunks=chunks,
        created_at=d.created_at,
    )


class PgFilingsStore:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self.sessionmaker = sessionmaker

    @staticmethod
    def _filter(stmt: Select[Any], f: SearchFilters) -> Select[Any]:
        if f.symbol:
            stmt = stmt.where(FilingChunk.symbol == f.symbol)
        if f.doc_type:
            stmt = stmt.where(FilingDocument.doc_type == f.doc_type)
        if f.fiscal_year:
            stmt = stmt.where(FilingDocument.fiscal_year == f.fiscal_year)
        if f.quarter:
            stmt = stmt.where(FilingDocument.quarter == f.quarter)
        return stmt

    async def find_by_sha(self, sha256: str) -> int | None:
        async with self.sessionmaker() as s:
            return await s.scalar(select(FilingDocument.id).where(FilingDocument.sha256 == sha256))

    async def add_document(
        self, meta: DocumentMeta, chunks: Sequence[ChunkIn], embeddings: Sequence[Sequence[float]]
    ) -> int:
        async with self.sessionmaker() as s:
            doc = FilingDocument(**meta.model_dump(exclude_none=False))
            s.add(doc)
            await s.flush()
            for i, (c, e) in enumerate(zip(chunks, embeddings, strict=True)):
                s.add(
                    FilingChunk(
                        document_id=doc.id,
                        symbol=meta.symbol,
                        chunk_index=i,
                        page_start=c.page_start,
                        page_end=c.page_end,
                        is_table=c.is_table,
                        token_count=c.token_count,
                        content=c.content,
                        embedding=list(e),
                        meta={
                            "doc_type": meta.doc_type,
                            "fiscal_year": meta.fiscal_year,
                            "quarter": meta.quarter,
                            "source_url": meta.source_url,
                        },
                    )
                )
            await s.commit()
            return doc.id

    async def vector_search(
        self, embedding: Sequence[float], filters: SearchFilters, k: int
    ) -> list[ChunkHit]:
        dist = FilingChunk.embedding.cosine_distance(list(embedding))
        stmt = (
            select(FilingChunk, FilingDocument, dist.label("dist"))
            .join(FilingDocument, FilingDocument.id == FilingChunk.document_id)
            .order_by(dist)
            .limit(k)
        )
        async with self.sessionmaker() as s:
            rows = (await s.execute(self._filter(stmt, filters))).all()
        return [_hit(c, d, 1 - dist_) for c, d, dist_ in rows]

    async def keyword_search(self, query: str, filters: SearchFilters, k: int) -> list[ChunkHit]:
        tsq = func.websearch_to_tsquery("english", query)
        rank = func.ts_rank_cd(FilingChunk.tsv, tsq)
        stmt = (
            select(FilingChunk, FilingDocument, rank.label("rank"))
            .join(FilingDocument, FilingDocument.id == FilingChunk.document_id)
            .where(FilingChunk.tsv.op("@@")(tsq))
            .order_by(rank.desc())
            .limit(k)
        )
        async with self.sessionmaker() as s:
            rows = (await s.execute(self._filter(stmt, filters))).all()
        return [_hit(c, d, r) for c, d, r in rows]

    async def get_document(self, doc_id: int) -> Document | None:
        async with self.sessionmaker() as s:
            d = await s.get(FilingDocument, doc_id)
            if d is None:
                return None
            n = await s.scalar(
                select(func.count())
                .select_from(FilingChunk)
                .where(FilingChunk.document_id == doc_id)
            )
            return _doc(d, int(n or 0))

    async def document_chunks(self, doc_id: int, page: int | None = None) -> list[ChunkHit]:
        stmt = (
            select(FilingChunk, FilingDocument)
            .join(FilingDocument, FilingDocument.id == FilingChunk.document_id)
            .where(FilingChunk.document_id == doc_id)
            .order_by(FilingChunk.chunk_index)
        )
        if page is not None:
            stmt = stmt.where(FilingChunk.page_start <= page, FilingChunk.page_end >= page)
        async with self.sessionmaker() as s:
            rows = (await s.execute(stmt)).all()
        return [_hit(c, d, 0.0) for c, d in rows]

    async def list_documents(self, symbol: str | None = None) -> list[Document]:
        n = (
            select(FilingChunk.document_id, func.count().label("n"))
            .group_by(FilingChunk.document_id)
            .subquery()
        )
        stmt = (
            select(FilingDocument, n.c.n)
            .outerjoin(n, n.c.document_id == FilingDocument.id)
            .order_by(
                FilingDocument.symbol,
                FilingDocument.fiscal_year.desc().nulls_last(),
                FilingDocument.quarter.desc().nulls_last(),
            )
        )
        if symbol:
            stmt = stmt.where(FilingDocument.symbol == symbol)
        async with self.sessionmaker() as s:
            rows = (await s.execute(stmt)).all()
        return [_doc(d, int(cnt or 0)) for d, cnt in rows]


# --- Local (dev) --------------------------------------------------------------------------

_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    "the a an and or of to in on for with by is are was were be as at it its this that "  # noqa: SIM905
    "from our we has have had will would can".split()
)


def tokenize(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if w not in _STOP]


class LocalFilingsStore:
    """JSON-file store with numpy cosine similarity and BM25 (k1=1.5, b=0.75)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = asyncio.Lock()
        self._data: dict[str, Any] | None = None

    def _load(self) -> dict[str, Any]:
        if self._data is None:
            if self.path.exists():
                self._data = json.loads(self.path.read_text(encoding="utf-8"))
            else:
                self._data = {"documents": [], "chunks": []}
        return self._data

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._load()), encoding="utf-8")
        tmp.replace(self.path)

    def _docs(self) -> dict[int, dict[str, Any]]:
        return {d["id"]: d for d in self._load()["documents"]}

    def _match(self, c: dict[str, Any], doc: dict[str, Any], f: SearchFilters) -> bool:
        return (
            (not f.symbol or doc["symbol"] == f.symbol)
            and (not f.doc_type or doc["doc_type"] == f.doc_type)
            and (not f.fiscal_year or doc.get("fiscal_year") == f.fiscal_year)
            and (not f.quarter or doc.get("quarter") == f.quarter)
        )

    def _hit(self, c: dict[str, Any], doc: dict[str, Any], score: float) -> ChunkHit:
        return ChunkHit(
            chunk_id=c["id"],
            document_id=doc["id"],
            doc_title=doc["title"],
            symbol=doc["symbol"],
            doc_type=doc["doc_type"],
            fiscal_year=doc.get("fiscal_year"),
            quarter=doc.get("quarter"),
            page_start=c["page_start"],
            page_end=c["page_end"],
            is_table=c["is_table"],
            content=c["content"],
            source_url=doc.get("source_url"),
            score=round(float(score), 6),
        )

    async def find_by_sha(self, sha256: str) -> int | None:
        return next((d["id"] for d in self._load()["documents"] if d["sha256"] == sha256), None)

    async def add_document(
        self, meta: DocumentMeta, chunks: Sequence[ChunkIn], embeddings: Sequence[Sequence[float]]
    ) -> int:
        async with self._lock:
            data = self._load()
            doc_id = max((d["id"] for d in data["documents"]), default=0) + 1
            next_chunk = max((c["id"] for c in data["chunks"]), default=0) + 1
            data["documents"].append(
                {**meta.model_dump(), "id": doc_id, "created_at": datetime.now(UTC).isoformat()}
            )
            for i, (c, e) in enumerate(zip(chunks, embeddings, strict=True)):
                data["chunks"].append(
                    {
                        **c.model_dump(),
                        "id": next_chunk + i,
                        "document_id": doc_id,
                        "embedding": [round(float(x), 6) for x in e],
                    }
                )
            self._save()
            return doc_id

    async def vector_search(
        self, embedding: Sequence[float], filters: SearchFilters, k: int
    ) -> list[ChunkHit]:
        docs = self._docs()
        cands = [
            c for c in self._load()["chunks"] if self._match(c, docs[c["document_id"]], filters)
        ]
        if not cands:
            return []
        m = np.array([c["embedding"] for c in cands], dtype=np.float32)
        q = np.array(embedding, dtype=np.float32)
        sims = (m @ q) / (np.linalg.norm(m, axis=1) * np.linalg.norm(q) + 1e-9)
        order = np.argsort(-sims)[:k]
        return [self._hit(cands[i], docs[cands[i]["document_id"]], sims[i]) for i in order]

    async def keyword_search(self, query: str, filters: SearchFilters, k: int) -> list[ChunkHit]:
        docs = self._docs()
        cands = [
            c for c in self._load()["chunks"] if self._match(c, docs[c["document_id"]], filters)
        ]
        terms = set(tokenize(query))
        if not cands or not terms:
            return []
        toks = [tokenize(c["content"]) for c in cands]
        avgdl = sum(len(t) for t in toks) / len(toks)
        df = Counter(w for t in toks for w in set(t) if w in terms)
        n = len(cands)
        scores = []
        for t in toks:
            tf = Counter(t)
            s = 0.0
            for w in terms:
                if tf[w]:
                    idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                    s += idf * tf[w] * 2.5 / (tf[w] + 1.5 * (0.25 + 0.75 * len(t) / avgdl))
            scores.append(s)
        order = sorted(range(n), key=lambda i: -scores[i])[:k]
        return [
            self._hit(cands[i], docs[cands[i]["document_id"]], scores[i])
            for i in order
            if scores[i] > 0
        ]

    async def get_document(self, doc_id: int) -> Document | None:
        d = self._docs().get(doc_id)
        if d is None:
            return None
        n = sum(1 for c in self._load()["chunks"] if c["document_id"] == doc_id)
        return Document(**{k: v for k, v in d.items() if k != "created_at"}, chunks=n)

    async def document_chunks(self, doc_id: int, page: int | None = None) -> list[ChunkHit]:
        doc = self._docs().get(doc_id)
        if doc is None:
            return []
        return [
            self._hit(c, doc, 0.0)
            for c in self._load()["chunks"]
            if c["document_id"] == doc_id
            and (page is None or c["page_start"] <= page <= c["page_end"])
        ]

    async def list_documents(self, symbol: str | None = None) -> list[Document]:
        out = []
        for d in self._load()["documents"]:
            if symbol and d["symbol"] != symbol:
                continue
            doc = await self.get_document(d["id"])
            if doc:
                out.append(doc)
        return out


def build_store() -> FilingsStore:
    from app.config import get_settings
    from app.db.session import create_engine, create_sessionmaker

    s = get_settings()
    if s.filings_store == "local":
        return LocalFilingsStore(Path(s.filings_dir) / "index" / "local_index.json")
    return PgFilingsStore(create_sessionmaker(create_engine(s.database_url)))
