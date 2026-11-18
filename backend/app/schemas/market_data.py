from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import Confidence


class MarketDataAnalysis(BaseModel):
    """LLM interpretation of price data. Numbers live in Finding.metrics, not here."""

    price_action: Literal["up", "down", "flat", "mixed"]
    summary: str = Field(description="2-4 sentences on recent price action and context")
    observations: list[str] = Field(default_factory=list, max_length=5)
    confidence: Confidence = Confidence.MEDIUM
