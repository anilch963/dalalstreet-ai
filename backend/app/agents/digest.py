"""Daily watchlist digest per stock (generated after 16:30 IST, cached)."""

from datetime import UTC, datetime
from typing import Any

from app.agents.base import AgentDeps, call_tool, headline_from, interpret, usable
from app.agents.guardrail import extract_numbers, source_values, verified
from app.config import get_settings
from app.core.market_calendar import now_ist
from app.schemas.digest import Digest, DigestLLM
from app.schemas.india_news import Headline

NAME = "digest"


def trend_label(snap: dict[str, Any]) -> str | None:
    sig = snap.get("signals") or {}
    if sig.get("ema20_above_ema50") is True and snap.get("supertrend_direction") == "up":
        return "uptrend"
    if sig.get("ema20_above_ema50") is False and snap.get("supertrend_direction") == "down":
        return "downtrend"
    return "mixed" if sig else None


def keep_verified(bullets: list[str], evidence: dict[str, Any]) -> tuple[list[str], int]:
    """Drop bullets containing numbers that don't match tool data."""
    sources = source_values({"digest": {"evidence": evidence}})
    tol = get_settings().guardrail_tolerance_pct
    kept = [
        b for b in bullets if all(verified(v, d, sources, tol) for _, v, d in extract_numbers(b))
    ]
    return kept, len(bullets) - len(kept)


async def generate(symbol: str, deps: AgentDeps) -> Digest:
    tb = deps.toolbox
    evidence: dict[str, Any] = {}
    q = await call_tool(tb, evidence, "quote", "get_quote", {"symbol": symbol})
    ind = await call_tool(tb, evidence, "indicators", "compute_indicators", {"symbol": symbol})
    news = await call_tool(
        tb, evidence, "news", "search_news", {"symbol": symbol, "days": 2, "limit": 5}
    )
    if not q:
        raise ValueError(f"no quote for {symbol}: {evidence['quote'].get('error')}")
    items = (news or {}).get("items", [])
    llm = await interpret(
        deps, NAME, DigestLLM, f"Daily digest for {symbol}", {"symbol": symbol, **usable(evidence)}
    )
    bullets, dropped = keep_verified(llm.bullets, evidence)
    headline = (
        llm.headline
        if keep_verified([llm.headline], evidence)[1] == 0
        else (f"{symbol} closed at ₹{q['price']:,.2f} ({q.get('change_pct') or 0:+.2f}%).")
    )
    return Digest(
        symbol=symbol,
        date=now_ist().date(),
        headline=headline,
        bullets=bullets,
        tone=llm.tone,
        price=q.get("price"),
        change_pct=q.get("change_pct"),
        rsi14=(ind or {}).get("rsi14"),
        trend=trend_label(ind or {}),
        news=[Headline.model_validate(headline_from(i)) for i in items[:3]],
        dropped_bullets=dropped,
        generated_at=datetime.now(UTC),
    )
