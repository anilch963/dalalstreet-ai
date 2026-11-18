"""alerts-mcp (port 8107): create / list / delete alert rules and dry-run checks.

Internal-only server (no public ingress): it trusts the `user_id` the API passes in.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.alerts.evaluator import evaluate
from app.alerts.monitor import MonitorStats, build_context
from app.schemas.alert import AlertRecord, AlertRuleSpec
from mcp_servers.common import create_server, deps

mcp = create_server(
    "alerts",
    "Manage price/indicator/flow/news alert rules for a user and dry-run them against "
    "current market data. Rules are validated; invalid rules are rejected with reasons.",
)


def _uid(user_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(user_id)
    except ValueError as exc:
        raise ValueError("invalid user_id") from exc


def _rule(rule: dict[str, Any]) -> AlertRuleSpec:
    try:
        return AlertRuleSpec.model_validate(rule)
    except ValidationError as exc:
        raise ValueError(f"invalid alert rule: {exc.errors()[0]['msg']}") from exc


def _store_error(exc: Exception) -> RuntimeError:
    return RuntimeError(f"Alert store unavailable ({type(exc).__name__}); is Postgres up?")


@mcp.tool()
async def create_alert(user_id: str, rule: dict[str, Any]) -> AlertRecord:
    """Validate and save an alert rule for a user."""
    spec = _rule(rule)
    try:
        return await deps.user_store().create_alert(_uid(user_id), spec)
    except (SQLAlchemyError, OSError) as exc:
        raise _store_error(exc) from exc


@mcp.tool()
async def list_alerts(user_id: str) -> list[AlertRecord]:
    """A user's alert rules, newest first."""
    try:
        return await deps.user_store().list_alerts(_uid(user_id))
    except (SQLAlchemyError, OSError) as exc:
        raise _store_error(exc) from exc


@mcp.tool()
async def delete_alert(user_id: str, alert_id: int) -> dict[str, bool]:
    """Delete one of a user's alert rules."""
    try:
        return {"deleted": await deps.user_store().delete_alert(_uid(user_id), alert_id)}
    except (SQLAlchemyError, OSError) as exc:
        raise _store_error(exc) from exc


class CheckResult(BaseModel):
    would_fire_now: bool
    current_value: float | None
    message: str
    note: str = "Crossing alerts fire on the next crossing after creation, not on creation."


@mcp.tool()
async def check_alert(rule: dict[str, Any]) -> CheckResult:
    """Dry-run: evaluate a rule against current data (as if the previous check was the
    opposite side of the level) to show what the alert would say."""
    spec = _rule(rule)
    rec = AlertRecord(id=0, user_id="dry-run", rule=spec)
    ctx = await build_context(
        [rec], deps.provider(), deps.repo(), datetime.now(UTC), MonitorStats()
    )
    snap = ctx.snapshots.get(spec.symbol or "")
    cur = None
    if snap:
        cur = {
            "price_cross": snap.price,
            "rsi": snap.rsi14,
            "pct_move": snap.change_pct,
            "dma_cross": snap.price,
        }.get(spec.condition.type)
    out = evaluate(spec.condition, ctx, {})
    return CheckResult(
        would_fire_now=out.fired,
        current_value=cur,
        message=out.message or "no data for this rule right now",
    )
