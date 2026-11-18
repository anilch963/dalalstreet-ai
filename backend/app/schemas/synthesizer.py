from datetime import datetime
from typing import Any

from pydantic import BaseModel

from app.schemas.common import DISCLAIMER, Citation, Metric


class ReportSection(BaseModel):
    agent: str
    title: str
    summary: str


class DataGap(BaseModel):
    agent: str
    status: str
    reason: str | None = None


class Report(BaseModel):
    """Final report: narrative markdown (LLM) + structured parts assembled in code."""

    title: str
    query: str
    intent: str
    subject: dict[str, Any]
    generated_at: datetime
    markdown: str
    sections: list[ReportSection]
    key_metrics: list[Metric]
    data_gaps: list[DataGap]
    citations: list[Citation]
    notes: list[str] = []
    revision: int = 0
    risk: dict[str, Any] | None = None
    guardrail: dict[str, Any] | None = None
    disclaimer: str = DISCLAIMER
