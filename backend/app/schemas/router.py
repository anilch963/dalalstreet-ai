from pydantic import BaseModel, Field

from app.schemas.common import Entities, Intent, Timeframe


class RouterLLMOutput(BaseModel):
    """What the LLM extracts from the user's message (raw, unresolved)."""

    intent: Intent
    company_mentions: list[str] = Field(
        default_factory=list,
        description="Companies/tickers exactly as the user wrote them, e.g. ['HDFC', 'infosys']",
    )
    sector: str | None = Field(None, description="Sector name if the question is about a sector")
    index: str | None = Field(None, description="NIFTY 50, SENSEX or BANK NIFTY if mentioned")
    timeframe: Timeframe = "medium_term"
    uses_previous_context: bool = Field(
        False, description="True if the message refers back to the previous question (it, its…)"
    )


class RouterOutput(BaseModel):
    intent: Intent
    entities: Entities
