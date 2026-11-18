from typing import Any, Literal

from pydantic import BaseModel, Field

RiskLevel = Literal["low", "moderate", "high"]


class RiskComponent(BaseModel):
    name: str
    score: float = Field(ge=0, le=100, description="0 = low risk, 100 = high risk")
    weight: float
    drivers: list[str]
    inputs: dict[str, Any] = {}


class RiskExplanationLLM(BaseModel):
    summary: str = Field(description="2-3 sentences naming the biggest risk drivers")


class RiskAssessment(BaseModel):
    symbol: str
    score: float  # weighted composite, 0..100
    level: RiskLevel
    components: list[RiskComponent]
    missing: list[str]
    weights: dict[str, float]
    summary: str
    method: str = "weighted composite of component scores (deterministic); weights in config"
