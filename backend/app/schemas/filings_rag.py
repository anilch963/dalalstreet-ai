from pydantic import BaseModel, Field

from app.schemas.common import Confidence


class FilingsAnswerLLM(BaseModel):
    answer_found: bool = Field(description="False if the sources do not answer the question")
    answer: str = Field(
        description="Markdown answer; cite every claim with source markers like [1] or [2][3]"
    )
    confidence: Confidence = Confidence.MEDIUM


class FilingCitation(BaseModel):
    n: int
    doc_id: int
    title: str
    page_start: int
    page_end: int
    url: str | None = None


class FilingsAnswer(BaseModel):
    question: str
    symbol: str | None
    answer_found: bool
    answer: str  # markers rewritten to [title, p. X]
    citations: list[FilingCitation]
    confidence: Confidence = Confidence.MEDIUM
    retrieval: str
    cached: bool = False
