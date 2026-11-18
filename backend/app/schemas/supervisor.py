from pydantic import BaseModel

from app.schemas.common import Intent


class SupervisorOutput(BaseModel):
    intent: Intent
    plan: list[str]  # agents that will run, in table order
    skipped: list[str]  # planned but not available in this build
    rationale: str
