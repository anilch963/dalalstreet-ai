"""Global Macro agent: global indices, commodities, FX, yields + global headlines."""

from typing import Any

from app.agents.base import (
    AgentDeps,
    call_tool,
    compact,
    headline_from,
    interpret,
    metric,
    numbered_headlines,
)
from app.schemas.common import Citation, Finding, Metric
from app.schemas.global_macro import MacroView, MacroViewLLM
from app.schemas.india_news import Headline

NAME = "global_macro"
NEWS_QUERY = "global stock markets Federal Reserve crude oil dollar"


async def run(inputs: dict[str, Any], deps: AgentDeps) -> Finding:
    evidence: dict[str, Any] = {}
    quotes = await call_tool(deps.toolbox, evidence, "global_indices", "get_global_indices", {})
    news = await call_tool(
        deps.toolbox,
        evidence,
        "global_news",
        "search_global_news",
        {"query": NEWS_QUERY, "days": 2, "limit": 10},
    )
    if not quotes:
        return Finding(
            agent=NAME, status="failed", reason="global market data unavailable", evidence=evidence
        )
    metrics: list[Metric | None] = []
    for q in quotes:
        metrics += [
            metric(
                f"{q['key']}_level",
                q["price"],
                "get_global_indices",
                q.get("unit"),
                q["name"],
                q.get("trade_date"),
            ),
            metric(
                f"{q['key']}_change_pct",
                q.get("change_pct"),
                "get_global_indices",
                "%",
                q["name"],
                q.get("trade_date"),
            ),
        ]
    items = (news or {}).get("items", [])
    llm = await interpret(
        deps,
        NAME,
        MacroViewLLM,
        inputs["query"],
        {"global_markets": quotes, "headlines": numbered_headlines(items)},
    )
    picked = [
        Headline.model_validate(headline_from(items[p.index], p.why_it_matters))
        for p in llm.picks
        if 0 <= p.index < len(items)
    ]
    view = MacroView(
        risk_tone=llm.risk_tone,
        drivers=llm.drivers,
        india_impact=llm.india_impact,
        headlines=picked,
        summary=llm.summary,
    )
    return Finding(
        agent=NAME,
        status="ok",
        output=view.model_dump(mode="json"),
        metrics=compact(metrics),
        evidence=evidence,
        citations=[Citation(source="yfinance", title="Global markets", agent=NAME)]
        + [Citation(source=h.source, title=h.title, url=h.url, agent=NAME) for h in picked],
    )
