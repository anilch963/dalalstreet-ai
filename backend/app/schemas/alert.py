"""Alert rules: a validated, discriminated union of conditions."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from app.providers.base import normalize_symbol

Direction = Literal["above", "below"]


class _SymbolCondition(BaseModel):
    symbol: str

    @field_validator("symbol")
    @classmethod
    def _canonical(cls, v: str) -> str:
        return normalize_symbol(v)


class PriceCross(_SymbolCondition):
    type: Literal["price_cross"] = "price_cross"
    level: float = Field(gt=0, description="price level in INR")
    direction: Direction


class PctMove(_SymbolCondition):
    type: Literal["pct_move"] = "pct_move"
    threshold_pct: float = Field(gt=0, le=50, description="day move vs previous close, %")
    direction: Literal["up", "down", "either"] = "either"


class RsiThreshold(_SymbolCondition):
    type: Literal["rsi"] = "rsi"
    level: float = Field(gt=0, lt=100)
    direction: Direction


class DmaCross(_SymbolCondition):
    type: Literal["dma_cross"] = "dma_cross"
    period: Literal[20, 50, 200]
    direction: Direction  # price crosses above/below the moving average


class FiiNetSell(BaseModel):
    type: Literal["fii_net_sell"] = "fii_net_sell"
    threshold_cr: float = Field(gt=0, description="alert when FII daily net selling >= X crore")


class NewsMention(_SymbolCondition):
    type: Literal["news"] = "news"
    keywords: list[str] = Field(default_factory=list, max_length=5)


AlertCondition = Annotated[
    PriceCross | PctMove | RsiThreshold | DmaCross | FiiNetSell | NewsMention,
    Field(discriminator="type"),
]


class AlertRuleSpec(BaseModel):
    condition: AlertCondition
    description: str = Field(max_length=300)
    cooldown_minutes: int = Field(1440, ge=5, le=10080)

    @property
    def symbol(self) -> str | None:
        return getattr(self.condition, "symbol", None)


class AlertRecord(BaseModel):
    id: int
    user_id: str
    rule: AlertRuleSpec
    is_active: bool = True
    created_at: datetime | None = None
    last_triggered_at: datetime | None = None


class AlertHit(BaseModel):
    alert_id: int
    user_id: str
    symbol: str | None
    rule_type: str
    message: str
    value: float | None = None
    triggered_at: datetime
