"""India News agent: relevant market/company news; headlines are picked by index."""

from typing import Any

from app.agents.base import AgentDeps, call_tool, headline_from, interpret, numbered_headlines
from app.schemas.common import Citation, Finding
from app.schemas.india_news import Headline, NewsDigest, NewsDigestLLM

NAME = "india_news"


async def gather(
    ent: dict[str, Any], deps: AgentDeps, evidence: dict[str, Any], days: int, limit: int
) -> list[dict[str, Any]]:
    """News items for the entities (symbols > sector keyword > latest market news)."""
    calls: list[tuple[str, dict[str, Any]]] = [
        (f"news:{sym}", {"symbol": sym, "days": days, "limit": limit})
        for sym in (ent.get("symbols") or [])[:2]
    ]
    if not calls and ent.get("sector"):
        calls.append(
            (f"news:{ent['sector']}", {"sector": ent["sector"], "days": days, "limit": limit})
        )
    if not calls:
        calls.append(("news:market", {"days": min(days, 3), "limit": limit}))
    items: dict[str, dict[str, Any]] = {}
    for label, args in calls:
        res = await call_tool(deps.toolbox, evidence, label, "search_news", args)
        for it in (res or {}).get("items", []):
            items.setdefault(it["url"], it)
    return sorted(items.values(), key=lambda i: i.get("published_at") or "", reverse=True)


async def run(inputs: dict[str, Any], deps: AgentDeps) -> Finding:
    evidence: dict[str, Any] = {}
    days = 7
    items = await gather(inputs["entities"], deps, evidence, days, 15)
    if not items:
        if evidence and all(isinstance(v, dict) and "error" in v for v in evidence.values()):
            return Finding(
                agent=NAME, status="failed", reason="news search unavailable", evidence=evidence
            )
        digest = NewsDigest(
            headlines=[],
            summary=f"No relevant news found in the last {days} days.",
            window_days=days,
        )
        return Finding(
            agent=NAME, status="ok", output=digest.model_dump(mode="json"), evidence=evidence
        )
    llm = await interpret(
        deps, NAME, NewsDigestLLM, inputs["query"], {"headlines": numbered_headlines(items)}, 14000
    )
    picked = [
        Headline.model_validate(headline_from(items[p.index], p.why_it_matters))
        for p in llm.picks
        if 0 <= p.index < len(items)
    ]
    digest = NewsDigest(
        headlines=picked, themes=llm.themes, tone=llm.tone, summary=llm.summary, window_days=days
    )
    return Finding(
        agent=NAME,
        status="ok",
        output=digest.model_dump(mode="json"),
        evidence=evidence,
        citations=[Citation(source=h.source, title=h.title, url=h.url, agent=NAME) for h in picked],
    )
