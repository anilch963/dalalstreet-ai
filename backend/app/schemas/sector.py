from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import Confidence


class SectorAnalysis(BaseModel):
    sector: str | None = Field(None, description="Sector analysed; null for a market-wide view")
    relative_performance: Literal["outperforming", "underperforming", "in_line", "mixed", "unclear"]
    leaders: list[str] = Field(default_factory=list, max_length=5, description="Symbols")
    laggards: list[str] = Field(default_factory=list, max_length=5, description="Symbols")
    observations: list[str] = Field(default_factory=list, max_length=5)
    summary: str
    confidence: Confidence = Confidence.MEDIUM
