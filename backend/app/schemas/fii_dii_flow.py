from typing import Literal

from pydantic import BaseModel, Field

Stance = Literal["net_buying", "net_selling", "mixed"]


class FlowAnalysis(BaseModel):
    fii_stance: Stance
    dii_stance: Stance
    observations: list[str] = Field(default_factory=list, max_length=5)
    summary: str
