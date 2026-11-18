"""Types shared by all agents and the graph."""

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field

DISCLAIMER = "For educational purposes only. Not investment advice."


class Intent(StrEnum):
    STOCK_DEEP_DIVE = "stock_deep_dive"
    STOCK_TECHNICAL = "stock_technical"
    STOCK_FUNDAMENTAL = "stock_fundamental"
    RESULTS_PREVIEW = "results_preview"
    SECTOR_ANALYSIS = "sector_analysis"
    INDEX_MOVE = "index_move"
    NEWS_SENTIMENT = "news_sentiment"
    FLOWS = "flows"
    MACRO_GEOPOLITICS = "macro_geopolitics"
    FILINGS_QA = "filings_qa"
    ALERT_SETUP = "alert_setup"
    GENERAL = "general"


STOCK_INTENTS = {
    Intent.STOCK_DEEP_DIVE,
    Intent.STOCK_TECHNICAL,
    Intent.STOCK_FUNDAMENTAL,
    Intent.RESULTS_PREVIEW,
    Intent.FILINGS_QA,
}

Timeframe = Literal["intraday", "short_term", "medium_term", "long_term"]


class Entities(BaseModel):
    symbols: list[str] = []  # canonical NSE symbols
    sector: str | None = None
    index: str | None = None  # NIFTY 50 | SENSEX | BANK NIFTY
    timeframe: Timeframe = "medium_term"
    notes: list[str] = []  # e.g. ambiguity decisions, shown to the user
    unresolved: list[str] = []  # mentions we could not map to a symbol


class Metric(BaseModel):
    """A number copied verbatim from a tool result (never produced by an LLM)."""

    name: str
    value: float | int | str | None
    unit: str | None = None
    symbol: str | None = None
    source: str  # tool name
    as_of: str | None = None


class Citation(BaseModel):
    source: str  # tool name, URL host or document title
    title: str | None = None
    url: str | None = None
    page: int | None = None
    doc_id: int | None = None
    agent: str | None = None


FindingStatus = Literal["ok", "failed", "skipped"]


class Finding(BaseModel):
    """Envelope every specialist returns. `evidence` keeps raw tool outputs so the
    guardrail can verify every number in the report against them."""

    agent: str
    status: FindingStatus
    reason: str | None = None
    started_at: datetime | None = None
    duration_ms: int | None = None
    output: dict[str, Any] | None = None
    metrics: list[Metric] = []
    evidence: dict[str, Any] = Field(default_factory=dict)
    citations: list[Citation] = []


class Confidence(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
