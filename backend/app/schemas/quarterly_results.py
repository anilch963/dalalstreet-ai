from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import Confidence

Trend = Literal["improving", "declining", "stable", "mixed", "unclear"]


class ResultsAnalysis(BaseModel):
    symbol: str
    latest_quarter: str = Field(description="Label from the data, e.g. 'Q2 FY27'")
    revenue_trend: Trend
    profit_trend: Trend
    margin_trend: Trend
    highlights: list[str] = Field(default_factory=list, max_length=5)
    summary: str
    confidence: Confidence = Confidence.MEDIUM


class ResultsReport(BaseModel):
    analyses: list[ResultsAnalysis]
