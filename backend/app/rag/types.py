"""Filings RAG data types."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

DocType = Literal[
    "annual_report", "results", "concall_transcript", "investor_presentation", "other"
]


class DocumentMeta(BaseModel):
    symbol: str
    doc_type: DocType = "other"
    title: str
    fiscal_year: int | None = None  # Indian FY, e.g. 2027
    quarter: int | None = None  # 1..4
    source_url: str | None = None
    local_path: str | None = None
    sha256: str | None = None
    pages: int | None = None


class Document(DocumentMeta):
    id: int
    chunks: int = 0
    created_at: datetime | None = None


class ChunkIn(BaseModel):
    content: str
    page_start: int
    page_end: int
    is_table: bool = False
    token_count: int


class SearchFilters(BaseModel):
    symbol: str | None = None
    doc_type: DocType | None = None
    fiscal_year: int | None = None
    quarter: int | None = None


class ChunkHit(BaseModel):
    chunk_id: int
    document_id: int
    doc_title: str
    symbol: str
    doc_type: str
    fiscal_year: int | None = None
    quarter: int | None = None
    page_start: int
    page_end: int
    is_table: bool = False
    content: str
    source_url: str | None = None
    score: float = 0.0  # final score used for ordering
    vector_rank: int | None = None
    keyword_rank: int | None = None
    rerank_score: float | None = None


class SearchResult(BaseModel):
    query: str
    filters: SearchFilters
    hits: list[ChunkHit]
    method: str = Field(description="e.g. 'hybrid(vector+fts)+rrf+rerank'")
