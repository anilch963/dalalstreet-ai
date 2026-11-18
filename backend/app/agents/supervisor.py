"""Supervisor: intent -> plan (see prompts/supervisor.md for the policy)."""

import logging
from collections.abc import Collection
from typing import Any

from app.graph.plans import PLANS
from app.schemas.common import Finding, Intent
from app.schemas.supervisor import SupervisorOutput

logger = logging.getLogger(__name__)


def build_plan(intent: Intent, registered: Collection[str]) -> SupervisorOutput:
    wanted = PLANS.get(intent, PLANS[Intent.GENERAL])
    plan = [a for a in wanted if a in registered]
    skipped = [a for a in wanted if a not in registered]
    for agent in skipped:
        logger.warning("planned agent not available; skipping", extra={"agent": agent})
    return SupervisorOutput(
        intent=intent,
        plan=plan,
        skipped=skipped,
        rationale=f"{intent.value}: {len(plan)} specialist(s) in parallel"
        + (f", {len(skipped)} unavailable" if skipped else ""),
    )


def supervisor_node(state: dict[str, Any], registered: Collection[str]) -> dict[str, Any]:
    out = build_plan(Intent(state["intent"]), registered)
    skipped = {
        a: Finding(
            agent=a, status="skipped", reason="agent not available in this build"
        ).model_dump(mode="json")
        for a in out.skipped
    }
    return {"plan": out.plan, "findings": skipped}
