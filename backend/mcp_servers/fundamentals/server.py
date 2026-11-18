"""fundamentals-mcp (port 8105): ratios, quarterly results, shareholding, peers, calendar."""

import asyncio
import contextlib
import logging
from datetime import date, timedelta
from statistics import median

from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from app.core.market_calendar import now_ist
from app.providers.base import ProviderError, SymbolNotFoundError, normalize_symbol
from app.providers.fundamentals import CalendarEvent, QuarterlyResults, Ratios, Shareholding
from mcp_servers.common import create_server, deps
from mcp_servers.market_data.server import constituents

logger = logging.getLogger(__name__)

mcp = create_server(
    "fundamentals",
    "Company fundamentals for NSE stocks. Money values are INR crore; ratios in percent "
    "unless the field name says otherwise. Quarters use the Indian fiscal year (Q1 = Apr–Jun).",
)

PEER_FIELDS = ("pe_ttm", "pb", "ev_to_ebitda", "roe_pct", "net_margin_pct", "dividend_yield_pct")


def _not_found(symbol: str, exc: Exception) -> ValueError:
    return ValueError(f"No fundamentals for {symbol!r}: {exc}")


@mcp.tool()
async def get_ratios(symbol: str) -> Ratios:
    """Valuation and quality ratios: market cap (₹ cr), P/E (TTM, forward), P/B, EV/EBITDA,
    ROE, ROA, margins, growth, dividend yield, EPS, debt/equity, 52-week range."""
    s = normalize_symbol(symbol)
    try:
        return await deps.fundamentals().get_ratios(s)
    except SymbolNotFoundError as exc:
        raise _not_found(s, exc) from exc


@mcp.tool()
async def get_quarterly_results(symbol: str, quarters: int = 8) -> QuarterlyResults:
    """Quarterly P&L (newest first): revenue, EBITDA, net profit (₹ cr), EPS, margins and
    YoY / QoQ growth (only when the exact comparison quarter exists in the data)."""
    s = normalize_symbol(symbol)
    try:
        results = await deps.fundamentals().get_quarterly(s)
    except SymbolNotFoundError as exc:
        raise _not_found(s, exc) from exc
    try:
        await deps.repo().upsert_quarterly(results)  # best-effort persistence
    except (SQLAlchemyError, OSError) as exc:
        logger.info("quarterly persistence skipped", extra={"error": repr(exc)})
    return results.model_copy(update={"quarters": results.quarters[: max(1, min(quarters, 12))]})


@mcp.tool()
async def get_shareholding(symbol: str) -> Shareholding:
    """Ownership: promoter/insider %, institutional %, institutions' share of free float."""
    s = normalize_symbol(symbol)
    try:
        return await deps.fundamentals().get_shareholding(s)
    except SymbolNotFoundError as exc:
        raise _not_found(s, exc) from exc


class PeerComparison(BaseModel):
    symbol: str
    basis: str  # "industry: IT Services" | "sector: Information Technology"
    target: Ratios | None
    peers: list[Ratios]
    peer_median: dict[str, float | None]
    unavailable: list[str]


@mcp.tool()
async def get_peers(symbol: str, limit: int = 5) -> PeerComparison:
    """Peers from the same NIFTY 50 industry (else sector) with their key ratios and the
    peer median for P/E, P/B, EV/EBITDA, ROE, net margin and dividend yield."""
    s = normalize_symbol(symbol)
    members = await constituents("NIFTY 50")
    me = next((m for m in members if m.symbol == s), None)
    if me is None:
        raise ValueError(f"{s} is not a NIFTY 50 constituent; peer set unavailable.")
    same_ind = [m for m in members if m.industry and m.industry == me.industry and m.symbol != s]
    same_sec = [m for m in members if m.sector == me.sector and m.symbol != s]
    group, basis = (
        (same_ind, f"industry: {me.industry}")
        if len(same_ind) >= 2
        else (same_sec, f"sector: {me.sector}")
    )
    group = group[: max(1, min(limit, 10))]
    sem = asyncio.Semaphore(4)
    unavailable: list[str] = []

    async def fetch(sym: str) -> Ratios | None:
        async with sem:
            try:
                return await deps.fundamentals().get_ratios(sym)
            except ProviderError:
                unavailable.append(sym)
                return None

    target, *peers = await asyncio.gather(fetch(s), *(fetch(m.symbol) for m in group))
    ok = [p for p in peers if p is not None]

    def med(field: str) -> float | None:
        vals = [getattr(p, field) for p in ok if getattr(p, field) is not None]
        return round(median(vals), 2) if vals else None

    return PeerComparison(
        symbol=s,
        basis=basis,
        target=target,
        peers=ok,
        peer_median={f: med(f) for f in PEER_FIELDS},
        unavailable=sorted(unavailable),
    )


class CalendarResult(BaseModel):
    start: date
    end: date
    symbol: str | None
    events: list[CalendarEvent]
    source: str
    note: str | None = None


@mcp.tool()
async def results_calendar(
    days_ahead: int = 30, days_back: int = 7, symbol: str | None = None
) -> CalendarResult:
    """Quarterly-results and ex-dividend dates between today-days_back and
    today+days_ahead, for NIFTY 50 (or one `symbol`)."""
    today = now_ist().date()
    start = today - timedelta(days=max(0, min(days_back, 90)))
    end = today + timedelta(days=max(0, min(days_ahead, 180)))
    sym = normalize_symbol(symbol) if symbol else None
    events: list[CalendarEvent] = []
    source, note = "results_calendar_db", None
    try:
        events = await deps.repo().events_between(start, end, sym)
    except (SQLAlchemyError, OSError) as exc:
        logger.warning("results_calendar: DB unavailable", extra={"error": repr(exc)})
        source = "unavailable"
    if not events and sym:
        try:
            live = await deps.fundamentals().get_events(sym)
        except ProviderError as exc:
            raise _not_found(sym, exc) from exc
        events = [e for e in live if start <= e.event_date <= end]
        source = "provider"
        with contextlib.suppress(SQLAlchemyError, OSError):
            await deps.repo().upsert_events(live)
    if not events and not sym:
        note = (
            "No events stored for this window. The calendar is filled by the daily "
            "fundamentals job (python -m app.scripts.ingest fundamentals)."
        )
    return CalendarResult(start=start, end=end, symbol=sym, events=events, source=source, note=note)
