"""Quarterly Results agent: recent quarters, growth, margins, next results date."""

from typing import Any

from app.agents.base import AgentDeps, call_tool, compact, interpret, metric, tool_errors, usable
from app.schemas.common import Citation, Finding, Metric
from app.schemas.quarterly_results import ResultsReport

NAME = "quarterly_results"
MAX_SYMBOLS = 2
QUARTER_FIELDS: dict[str, str] = {
    "revenue_cr": "INR crore",
    "net_profit_cr": "INR crore",
    "ebitda_margin_pct": "%",
    "net_margin_pct": "%",
    "revenue_yoy_pct": "%",
    "net_profit_yoy_pct": "%",
    "revenue_qoq_pct": "%",
    "net_profit_qoq_pct": "%",
    "eps": "INR",
}


async def run(inputs: dict[str, Any], deps: AgentDeps) -> Finding:
    symbols = (inputs["entities"].get("symbols") or [])[:MAX_SYMBOLS]
    if not symbols:
        return Finding(agent=NAME, status="skipped", reason="no company to analyse")
    tb = deps.toolbox
    evidence: dict[str, Any] = {}
    metrics: list[Metric | None] = []
    for sym in symbols:
        q = await call_tool(
            tb,
            evidence,
            f"quarterly:{sym}",
            "get_quarterly_results",
            {"symbol": sym, "quarters": 8},
        )
        cal = await call_tool(
            tb,
            evidence,
            f"calendar:{sym}",
            "results_calendar",
            {"symbol": sym, "days_ahead": 90, "days_back": 45},
        )
        if q and q.get("quarters"):
            latest = q["quarters"][0]
            metrics += [
                metric(k, latest.get(k), "get_quarterly_results", u, sym, latest["label"])
                for k, u in QUARTER_FIELDS.items()
            ]
        for ev in (cal or {}).get("events", []):
            metrics.append(
                metric(f"{ev['event']}_date", ev["event_date"], "results_calendar", None, sym)
            )
    data = usable(evidence)
    if not any(k.startswith("quarterly:") for k in data):
        return Finding(
            agent=NAME,
            status="failed",
            reason=f"no quarterly data: {tool_errors(evidence)}",
            evidence=evidence,
        )
    report = await interpret(deps, NAME, ResultsReport, inputs["query"], data, 16000)
    return Finding(
        agent=NAME,
        status="ok",
        output=report.model_dump(mode="json"),
        metrics=compact(metrics),
        evidence=evidence,
        citations=[
            Citation(source="fundamentals-mcp", title="Quarterly results (yfinance)", agent=NAME)
        ],
    )
