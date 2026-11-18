from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import Confidence

Quality = Literal["strong", "average", "weak", "unclear"]


class FundamentalAnalysis(BaseModel):
    symbol: str
    valuation_vs_peers: Literal["premium", "discount", "in_line", "unclear"]
    profitability: Quality
    balance_sheet: Quality
    strengths: list[str] = Field(default_factory=list, max_length=4)
    concerns: list[str] = Field(default_factory=list, max_length=4)
    summary: str
    confidence: Confidence = Confidence.MEDIUM


class FundamentalReport(BaseModel):
    analyses: list[FundamentalAnalysis]
