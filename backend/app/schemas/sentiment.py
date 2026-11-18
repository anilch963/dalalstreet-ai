from typing import Literal

from pydantic import BaseModel, Field


class HeadlineScore(BaseModel):
    index: int
    score: float = Field(ge=-1, le=1, description="-1 very negative .. +1 very positive")


class SentimentScoresLLM(BaseModel):
    scores: list[HeadlineScore]
    summary: str = Field(description="2-3 sentences on what drives the sentiment")


class SentimentAnalysis(BaseModel):
    subject: str
    label_7d: Literal["positive", "negative", "neutral", "no_data"]
    label_30d: Literal["positive", "negative", "neutral", "no_data"]
    trend: Literal["improving", "deteriorating", "stable", "unclear"]
    summary: str
    method: str = "LLM-scored headlines (-1..+1), simple mean per window"
