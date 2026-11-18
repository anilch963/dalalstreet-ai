"""Market Data agent: quotes, returns, 52-week range, index context, breadth."""

from typing import Any

from app.agents.base import AgentDeps, call_tool, compact, interpret, metric
from app.schemas.common import Citation, Finding, Metric
from app.schemas.market_data import MarketDataAnalysis

NAME = "market_data"
RETURN_WINDOWS = {"return_1w": 5, "return_1m": 21, "return_3m": 63, "return_1y": 252}


def price_stats(bars: list[dict[str, Any]]) -> dict[str, float | None]:
    """Returns and 52-week range computed from OHLCV tool output (oldest -> newest)."""
    closes = [b["close"] for b in bars]
    if not closes:
        return {}
    last = closes[-1]
    out: dict[str, float | None] = {}
    for key, n in RETURN_WINDOWS.items():
        out[key] = round((last / closes[-1 - n] - 1) * 100, 2) if len(closes) > n else None
    window = bars[-252:]
    hi, lo = max(b["high"] for b in window), min(b["low"] for b in window)
    out.update(
        high_52w=round(hi, 2),
        low_52w=round(lo, 2),
        pct_from_52w_high=round((last / hi - 1) * 100, 2),
        pct_above_52w_low=round((last / lo - 1) * 100, 2),
    )
    return out


async def run(inputs: dict[str, Any], deps: AgentDeps) -> Finding:
    entities = inputs["entities"]
    symbols: list[str] = entities.get("symbols") or []
    index = entities.get("index") or "NIFTY 50"
    evidence: dict[str, Any] = {}
    metrics: list[Metric | None] = []
    tb = deps.toolbox

    for sym in symbols:
        q = await call_tool(tb, evidence, f"quote:{sym}", "get_quote", {"symbol": sym})
        o = await call_tool(tb, evidence, f"ohlcv:{sym}", "get_ohlcv", {"symbol": sym, "days": 400})
        if q:
            as_of = q.get("trade_date")
            metrics += [
                metric("price", q["price"], "get_quote", "INR", sym, as_of),
                metric("change_pct", q.get("change_pct"), "get_quote", "%", sym, as_of),
                metric("previous_close", q.get("previous_close"), "get_quote", "INR", sym, as_of),
                metric("volume", q.get("volume"), "get_quote", "shares", sym, as_of),
            ]
        if o and o.get("bars"):
            stats = price_stats(o["bars"])
            evidence[f"stats:{sym}"] = stats
            for k, v in stats.items():
                unit = "INR" if k in ("high_52w", "low_52w") else "%"
                metrics.append(metric(k, v, "get_ohlcv", unit, sym, o["bars"][-1]["date"]))

    iq = await call_tool(tb, evidence, f"index:{index}", "get_index", {"name": index})
    if iq:
        metrics += [
            metric(
                "index_level",
                iq["price"],
                "get_index",
                "points",
                iq["symbol"],
                iq.get("trade_date"),
            ),
            metric(
                "index_change_pct",
                iq.get("change_pct"),
                "get_index",
                "%",
                iq["symbol"],
                iq.get("trade_date"),
            ),
        ]
    if not symbols:
        b = await call_tool(
            tb, evidence, f"breadth:{index}", "get_market_breadth", {"index": index}
        )
        if b:
            metrics += [
                metric("advances", b["advances"], "get_market_breadth", None, None, b["as_of"]),
                metric("declines", b["declines"], "get_market_breadth", None, None, b["as_of"]),
            ]

    usable = {k: v for k, v in evidence.items() if not (isinstance(v, dict) and "error" in v)}
    if not usable:
        errors = "; ".join(v["error"] for v in evidence.values() if isinstance(v, dict))
        return Finding(
            agent=NAME, status="failed", reason=f"no market data: {errors}", evidence=evidence
        )

    analysis = await interpret(deps, NAME, MarketDataAnalysis, inputs["query"], usable)
    return Finding(
        agent=NAME,
        status="ok",
        output=analysis.model_dump(mode="json"),
        metrics=compact(metrics),
        evidence=evidence,
        citations=[Citation(source="yfinance", title="Market data (delayed)", agent=NAME)],
    )
