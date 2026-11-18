from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import Confidence


class TechnicalAnalysis(BaseModel):
    """Structured response of the technical ReAct agent (one symbol)."""

    symbol: str
    trend: Literal["uptrend", "downtrend", "sideways"]
    momentum: Literal["strong_positive", "positive", "neutral", "negative", "strong_negative"]
    signals: list[str] = Field(
        default_factory=list,
        max_length=6,
        description="Indicator observations, each citing the indicator, e.g. 'RSI14 at 72.9 is "
        "in overbought territory'",
    )
    key_levels: str = Field(description="Nearest support/resistance and pivots, quoted from tools")
    summary: str = Field(description="3-5 sentence technical picture")
    confidence: Confidence = Confidence.MEDIUM


class TechnicalReport(BaseModel):
    analyses: list[TechnicalAnalysis]
