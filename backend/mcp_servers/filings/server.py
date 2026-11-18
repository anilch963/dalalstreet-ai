"""filings-mcp (port 8106): hybrid search over company filings + semantic answer cache."""

import logging
from typing import Any

from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from app.config import get_settings
from app.providers.base import normalize_symbol
from app.rag.retrieval import hybrid_search
from app.rag.types import ChunkHit, DocType, Document, SearchFilters, SearchResult
from mcp_servers.common import create_server, deps

logger = logging.getLogger(__name__)

mcp = create_server(
    "filings",
    "Search NSE company filings (annual reports, results, concall transcripts, investor "
    "presentations). Every hit carries document title and page numbers for citation.",
)


def _store_error(exc: Exception) -> RuntimeError:
    return RuntimeError(f"Filings store unavailable: {exc.__class__.__name__}. Is it migrated?")


@mcp.tool()
async def vector_search(
    query: str,
    symbol: str | None = None,
    doc_type: DocType | None = None,
    fiscal_year: int | None = None,
    quarter: int | None = None,
    k: int = 8,
    rerank: bool = True,
) -> SearchResult:
    """Hybrid search (vector + full-text, reciprocal rank fusion, cross-encoder rerank when
    available) over ingested filings. Filter by NSE `symbol`, `doc_type`, Indian
    `fiscal_year` (e.g. 2027) and `quarter` (1–4). Returns chunks with page numbers."""
    q = query.strip()
    if not q:
        raise ValueError("query is required")
    s = get_settings()
    filters = SearchFilters(
        symbol=normalize_symbol(symbol) if symbol else None,
        doc_type=doc_type,
        fiscal_year=fiscal_year,
        quarter=quarter,
    )
    try:
        return await hybrid_search(
            deps.filings_store(),
            deps.embedder(),
            q,
            filters,
            k=max(1, min(k, 20)),
            candidates=s.rag_candidates,
            reranker=deps.reranker() if rerank else None,
            rerank_pool=s.rerank_pool,
            rerank_timeout_s=s.rerank_timeout_s,
        )
    except (SQLAlchemyError, OSError) as exc:
        raise _store_error(exc) from exc


class DocumentDetail(BaseModel):
    document: Document
    chunks: list[ChunkHit]


@mcp.tool()
async def get_document(doc_id: int, page: int | None = None) -> DocumentDetail:
    """Document metadata plus its chunks (all chunks covering `page` if given, else the
    first 5) — use to read more context around a search hit."""
    try:
        store = deps.filings_store()
        doc = await store.get_document(doc_id)
        if doc is None:
            raise ValueError(f"document {doc_id} not found")
        chunks = await store.document_chunks(doc_id, page)
    except (SQLAlchemyError, OSError) as exc:
        raise _store_error(exc) from exc
    return DocumentDetail(document=doc, chunks=chunks if page is not None else chunks[:5])


@mcp.tool()
async def list_documents(symbol: str | None = None) -> list[Document]:
    """Ingested filings (optionally for one NSE symbol), newest fiscal period first."""
    try:
        return await deps.filings_store().list_documents(
            normalize_symbol(symbol) if symbol else None
        )
    except (SQLAlchemyError, OSError) as exc:
        raise _store_error(exc) from exc


class CacheLookup(BaseModel):
    hit: bool
    answer: dict[str, Any] | None = None


@mcp.tool()
async def answer_cache_lookup(question: str, symbol: str | None = None) -> CacheLookup:
    """Semantic cache (RedisVL, 24h) of previous filings answers for this symbol."""
    answer = await deps.answer_cache().lookup(
        question, normalize_symbol(symbol) if symbol else None
    )
    return CacheLookup(hit=answer is not None, answer=answer)


@mcp.tool()
async def answer_cache_store(
    question: str, answer: dict[str, Any], symbol: str | None = None
) -> dict[str, bool]:
    """Store a cited filings answer in the semantic cache."""
    await deps.answer_cache().store(question, normalize_symbol(symbol) if symbol else None, answer)
    return {"stored": True}
