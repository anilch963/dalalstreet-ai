from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.india_news import Headline, HeadlinePick


class MacroViewLLM(BaseModel):
    risk_tone: Literal["risk_on", "risk_off", "mixed"]
    drivers: list[str] = Field(default_factory=list, max_length=5)
    india_impact: str
    picks: list[HeadlinePick] = Field(default_factory=list, max_length=4)
    summary: str


class MacroView(BaseModel):
    risk_tone: Literal["risk_on", "risk_off", "mixed"]
    drivers: list[str]
    india_impact: str
    headlines: list[Headline]
    summary: str
