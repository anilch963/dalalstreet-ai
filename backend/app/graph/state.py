"""Graph state.

`findings` merges like operator.or_ and `citations` concatenates like operator.add, so
parallel specialists can write without conflicts. Both accept a RESET marker (written
by the router at the start of each turn) so a follow-up question on the same
checkpointed thread starts with a clean slate while `history` is preserved.
"""

import operator
from typing import Annotated, Any, TypedDict

RESET: dict[str, Any] = {"__reset__": True}


def merge_findings(left: dict[str, Any] | None, right: dict[str, Any] | None) -> dict[str, Any]:
    if right is not None and right.get("__reset__"):
        return {}
    return operator.or_(left or {}, right or {})


def add_citations(
    left: list[dict[str, Any]] | None, right: list[dict[str, Any]] | None
) -> list[dict[str, Any]]:
    if right and right[0].get("__reset__"):
        return list(right[1:])
    return operator.add(left or [], right or [])


class AnalysisState(TypedDict, total=False):
    # input
    query: str
    forced_intent: str | None  # set by /analyze/* endpoints to skip classification
    forced_symbols: list[str] | None
    forced_sector: str | None
    forced_index: str | None
    user_id: str | None  # authenticated user (alerts are saved for them)
    # router / supervisor
    intent: str
    entities: dict[str, Any]
    plan: list[str]
    # specialists
    findings: Annotated[dict[str, Any], merge_findings]
    citations: Annotated[list[dict[str, Any]], add_citations]
    # synthesis + quality loop
    report: dict[str, Any] | None
    guardrail: dict[str, Any] | None
    revision: int
    corrections: list[str]
    # conversation memory (checkpointed per thread)
    history: Annotated[list[dict[str, Any]], operator.add]


class AgentInput(TypedDict):
    """Payload each specialist receives via Send."""

    query: str
    intent: str
    entities: dict[str, Any]
    findings: dict[str, Any]  # only populated for agents that run after the fan-out
    user_id: str | None
