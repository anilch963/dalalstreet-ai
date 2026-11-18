"""Fundamental Analysis agent: ratios, peer comparison, shareholding."""

from typing import Any

from app.agents.base import AgentDeps, call_tool, compact, interpret, metric, tool_errors, usable
from app.schemas.common import Citation, Finding, Metric
from app.schemas.fundamental import FundamentalReport

NAME = "fundamental"
MAX_SYMBOLS = 2
RATIO_UNITS: dict[str, str | None] = {
    "market_cap_cr": "INR crore",
    "pe_ttm": "x",
    "pe_forward": "x",
    "pb": "x",
    "ev_to_ebitda": "x",
    "roe_pct": "%",
    "operating_margin_pct": "%",
    "net_margin_pct": "%",
    "revenue_growth_yoy_pct": "%",
    "earnings_growth_yoy_pct": "%",
    "dividend_yield_pct": "%",
    "debt_to_equity": None,
}


async def run(inputs: dict[str, Any], deps: AgentDeps) -> Finding:
    symbols = (inputs["entities"].get("symbols") or [])[:MAX_SYMBOLS]
    if not symbols:
        return Finding(agent=NAME, status="skipped", reason="no company to analyse")
    tb = deps.toolbox
    evidence: dict[str, Any] = {}
    metrics: list[Metric | None] = []
    for sym in symbols:
        r = await call_tool(tb, evidence, f"ratios:{sym}", "get_ratios", {"symbol": sym})
        p = await call_tool(tb, evidence, f"peers:{sym}", "get_peers", {"symbol": sym})
        h = await call_tool(tb, evidence, f"holders:{sym}", "get_shareholding", {"symbol": sym})
        if r:
            metrics += [metric(k, r.get(k), "get_ratios", u, sym) for k, u in RATIO_UNITS.items()]
        if p:
            metrics += [
                metric(f"peer_median_{k}", v, "get_peers", RATIO_UNITS.get(k), sym)
                for k, v in (p.get("peer_median") or {}).items()
            ]
        if h:
            metrics += [
                metric(
                    "promoter_or_insider_pct",
                    h.get("promoter_or_insider_pct"),
                    "get_shareholding",
                    "%",
                    sym,
                ),
                metric("institutions_pct", h.get("institutions_pct"), "get_shareholding", "%", sym),
            ]
    data = usable(evidence)
    if not any(k.startswith("ratios:") for k in data):
        return Finding(
            agent=NAME,
            status="failed",
            reason=f"no fundamentals: {tool_errors(evidence)}",
            evidence=evidence,
        )
    report = await interpret(deps, NAME, FundamentalReport, inputs["query"], data, 16000)
    return Finding(
        agent=NAME,
        status="ok",
        output=report.model_dump(mode="json"),
        metrics=compact(metrics),
        evidence=evidence,
        citations=[
            Citation(source="fundamentals-mcp", title="Company financials (yfinance)", agent=NAME)
        ],
    )
