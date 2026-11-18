from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import DISCLAIMER
from app.schemas.india_news import Headline


class DigestLLM(BaseModel):
    headline: str = Field(description="One line on today's session for this stock")
    bullets: list[str] = Field(default_factory=list, max_length=3)
    tone: Literal["positive", "negative", "mixed", "neutral"]


class Digest(BaseModel):
    symbol: str
    date: date
    headline: str
    bullets: list[str]
    tone: str
    price: float | None = None
    change_pct: float | None = None
    rsi14: float | None = None
    trend: str | None = None  # from deterministic EMA/Supertrend labels
    news: list[Headline] = []
    dropped_bullets: int = 0  # bullets removed by the number check
    generated_at: datetime
    disclaimer: str = DISCLAIMER
