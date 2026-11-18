"""FII/DII Flow agent: institutional cash-market flows and their trend (₹ crore)."""

from typing import Any

from app.agents.base import AgentDeps, call_tool, compact, interpret, metric, usable
from app.schemas.common import Citation, Finding, Metric
from app.schemas.fii_dii_flow import FlowAnalysis

NAME = "fii_dii_flow"
UNIT = "INR crore"
TREND_KEYS = (
    "fii_net_5d",
    "dii_net_5d",
    "fii_net_20d",
    "dii_net_20d",
    "fii_net_total",
    "dii_net_total",
)


async def run(inputs: dict[str, Any], deps: AgentDeps) -> Finding:
    evidence: dict[str, Any] = {}
    daily = await call_tool(deps.toolbox, evidence, "fii_dii", "get_fii_dii", {"days": 10})
    trend = await call_tool(deps.toolbox, evidence, "fii_dii_trend", "fii_dii_trend", {"days": 30})
    if not daily or not daily.get("days_available"):
        reason = (daily or {}).get("note") or evidence.get("fii_dii", {}).get("error")
        return Finding(
            agent=NAME,
            status="failed",
            reason=f"no FII/DII data: {reason or 'not ingested'}",
            evidence=evidence,
        )
    latest = daily["rows"][0]
    d = latest["trade_date"]
    metrics: list[Metric | None] = [
        metric("fii_net_latest", latest.get("fii_net"), "get_fii_dii", UNIT, None, d),
        metric("dii_net_latest", latest.get("dii_net"), "get_fii_dii", UNIT, None, d),
    ]
    if trend:
        metrics += [
            metric(k, trend.get(k), "fii_dii_trend", UNIT, None, trend.get("end_date"))
            for k in TREND_KEYS
        ]
        metrics += [
            metric("fii_streak_days", trend["fii_streak"]["days"], "fii_dii_trend", "days"),
            metric("dii_streak_days", trend["dii_streak"]["days"], "fii_dii_trend", "days"),
        ]
    analysis = await interpret(deps, NAME, FlowAnalysis, inputs["query"], usable(evidence))
    return Finding(
        agent=NAME,
        status="ok",
        output=analysis.model_dump(mode="json"),
        metrics=compact(metrics),
        evidence=evidence,
        citations=[Citation(source="NSE", title="FII/DII cash market activity", agent=NAME)],
    )
