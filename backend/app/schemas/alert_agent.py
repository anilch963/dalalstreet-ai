from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.alert import AlertRuleSpec

RuleType = Literal["price_cross", "pct_move", "rsi", "dma_cross", "fii_net_sell", "news"]


class AlertParseLLM(BaseModel):
    """Flat extraction (robust for LLM structured output); code builds the typed rule."""

    understood: bool
    type: RuleType | None = None
    company: str | None = Field(None, description="Company/ticker exactly as the user wrote it")
    level: float | None = Field(None, description="Price level (INR) or RSI level")
    direction: Literal["above", "below", "up", "down", "either"] | None = None
    threshold_pct: float | None = None
    period: int | None = Field(None, description="Moving-average period: 20, 50 or 200")
    threshold_cr: float | None = Field(None, description="FII net selling threshold, INR crore")
    keywords: list[str] = Field(default_factory=list)
    description: str = Field("", description="One-line plain-English restatement of the alert")
    clarification: str | None = Field(None, description="Question to ask if not understood")


class AlertSetupResult(BaseModel):
    status: Literal["created", "needs_login", "needs_clarification"]
    rule: AlertRuleSpec | None = None
    alert_id: int | None = None
    summary: str
    errors: list[str] = []
