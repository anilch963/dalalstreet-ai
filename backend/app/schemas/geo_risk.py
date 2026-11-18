from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.india_news import Headline

Severity = Literal["low", "medium", "high"]


class RegionRiskLLM(BaseModel):
    region: str = Field(description="Region key from the exposure map")
    headline_indices: list[int] = Field(default_factory=list, max_length=3)
    impact: Literal["headwind", "tailwind", "mixed"]
    severity: Severity
    explanation: str


class GeoRiskLLM(BaseModel):
    risks: list[RegionRiskLLM] = Field(default_factory=list, max_length=5)
    overall_level: Literal["low", "elevated", "high"]
    summary: str


class RegionRisk(BaseModel):
    region: str
    label: str
    affected_sectors: list[str]
    affected_symbols: list[str]
    impact: Literal["headwind", "tailwind", "mixed"]
    severity: Severity
    explanation: str
    headlines: list[Headline]


class GeoRiskAssessment(BaseModel):
    risks: list[RegionRisk]
    overall_level: Literal["low", "elevated", "high"]
    summary: str
