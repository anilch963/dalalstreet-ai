from typing import Literal

from pydantic import BaseModel, Field


class HeadlinePick(BaseModel):
    index: int = Field(description="Index of the headline in the provided list")
    why_it_matters: str


class NewsDigestLLM(BaseModel):
    """LLM output: picks headlines BY INDEX so titles/URLs are never rewritten."""

    picks: list[HeadlinePick] = Field(default_factory=list, max_length=6)
    themes: list[str] = Field(default_factory=list, max_length=4)
    tone: Literal["positive", "negative", "mixed", "neutral"]
    summary: str


class Headline(BaseModel):
    title: str
    url: str
    source: str
    published_at: str | None = None
    why_it_matters: str | None = None


class NewsDigest(BaseModel):
    headlines: list[Headline]
    themes: list[str] = []
    tone: Literal["positive", "negative", "mixed", "neutral"] = "neutral"
    summary: str
    window_days: int
