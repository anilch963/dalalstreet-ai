"""market-data-mcp (port 8101): quotes, OHLCV, indices, breadth, sectors, symbol lookup,
global cues."""

import asyncio
import logging
from datetime import date, timedelta
from statistics import mean
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from app.core.market_calendar import now_ist
from app.providers.base import (
    GlobalQuote,
    OhlcvSeries,
    ProviderError,
    Quote,
    SymbolNotFoundError,
    normalize_index,
    normalize_symbol,
)
from app.repositories.market import ClosePoint, SymbolInfo
from app.services.symbol_search import SymbolMatch, rank_symbols
from mcp_servers.common import create_server, deps

logger = logging.getLogger(__name__)

mcp = create_server(
    "market_data",
    "Indian market data. Symbols are canonical NSE symbols (e.g. RELIANCE, TCS, M&M) or "
    "index names (NIFTY 50, SENSEX, BANK NIFTY). Use symbol_lookup when unsure of a symbol.",
)

INDEX_NAMES = {"NIFTY50": "NIFTY 50", "BANKNIFTY": "BANK NIFTY", "SENSEX": "SENSEX"}
HISTORY_POINTS = 22  # enough for 1d / 1w (5) / 1m (21) changes
MIN_DB_COVERAGE = 0.8


def resolve(symbol: str) -> str:
    """Index alias -> index code, otherwise canonical NSE symbol."""
    try:
        return normalize_index(symbol)
    except ValueError:
        return normalize_symbol(symbol)


# --- constituents + recent closes (DB first, provider fallback) --------------------------


async def constituents(index_name: str) -> list[SymbolInfo]:
    try:
        members = await deps.repo().list_symbols(index=index_name)
    except (SQLAlchemyError, OSError) as exc:
        logger.warning("constituents: DB unavailable", extra={"error": repr(exc)})
        members = []
    if not members and index_name == "NIFTY 50":
        from app.scripts.seed_symbols import load_local_constituents

        members = [
            SymbolInfo(**c.model_dump(), index_membership=["NIFTY 50"])
            for c in load_local_constituents()
        ]
    return members


async def recent_closes(symbols: list[str]) -> tuple[dict[str, list[ClosePoint]], str]:
    """Newest-first closes per symbol. Stored EOD data, topped up from the provider."""
    source = "eod_ohlcv_db"
    try:
        closes = await deps.repo().latest_closes(symbols, n=HISTORY_POINTS)
    except (SQLAlchemyError, OSError) as exc:
        logger.warning("recent_closes: DB unavailable", extra={"error": repr(exc)})
        closes = {}
    if len([s for s in symbols if len(closes.get(s, [])) >= 2]) < MIN_DB_COVERAGE * len(symbols):
        source = "provider_ohlcv" if not closes else "eod_ohlcv_db+provider_ohlcv"
        sem = asyncio.Semaphore(8)

        async def fetch(sym: str) -> None:
            async with sem:
                try:
                    series = await history(sym, 45)
                except ProviderError:
                    return
            closes[sym] = [
                ClosePoint(trade_date=b.date, close=b.close)
                for b in reversed(series.bars[-HISTORY_POINTS:])
            ]

        await asyncio.gather(*(fetch(s) for s in symbols if len(closes.get(s, [])) < 2))
    return closes, source


HISTORY_WINDOWS = (800, 1600, 3650)  # calendar days


async def history(symbol: str, days: int, interval: Literal["1d", "1wk"] = "1d") -> OhlcvSeries:
    """OHLCV for the last `days`, fetched in a canonical window and sliced locally, so
    every tool asking for <= 800 days of a symbol shares ONE cached download."""
    days = max(5, min(days, 3650))
    window = next(w for w in HISTORY_WINDOWS if w >= days)
    today = now_ist().date()
    series = await deps.provider().get_ohlcv(
        resolve(symbol), start=today - timedelta(days=window), interval=interval
    )
    start = today - timedelta(days=days)
    return series.model_copy(update={"bars": [b for b in series.bars if b.date >= start]})


def _chg(points: list[ClosePoint], back: int) -> float | None:
    if len(points) <= back or not points[back].close:
        return None
    return round((points[0].close / points[back].close - 1) * 100, 2)


# --- models ------------------------------------------------------------------------------


class Mover(BaseModel):
    symbol: str
    close: float
    previous_close: float
    change_pct: float


class Breadth(BaseModel):
    index: str
    as_of: date | None
    previous_date: date | None
    advances: int
    declines: int
    unchanged: int
    total: int
    missing: list[str]
    advance_decline_ratio: float | None
    top_gainers: list[Mover]
    top_losers: list[Mover]
    source: str
    note: str = "Computed from the last two daily closes (EOD), not intraday."


class MemberPerformance(BaseModel):
    symbol: str
    name: str
    close: float
    change_1d_pct: float | None
    change_1w_pct: float | None
    change_1m_pct: float | None


class SectorStats(BaseModel):
    sector: str
    members: list[MemberPerformance]
    avg_change_1d_pct: float | None
    avg_change_1w_pct: float | None
    avg_change_1m_pct: float | None
    advances_1d: int
    declines_1d: int


class SectorPerformance(BaseModel):
    index: str
    as_of: date | None
    index_avg_change_1d_pct: float | None  # equal-weighted across constituents
    index_avg_change_1w_pct: float | None
    index_avg_change_1m_pct: float | None
    sectors: list[SectorStats]  # sorted by 1d change, best first
    missing: list[str]
    source: str
    note: str = "Equal-weighted averages of constituent close-to-close changes."


def _avg(values: list[float | None]) -> float | None:
    vals = [v for v in values if v is not None]
    return round(mean(vals), 2) if vals else None


# --- tools -------------------------------------------------------------------------------


@mcp.tool()
async def get_quote(symbol: str) -> Quote:
    """Latest quote (price, previous close, change %, day range, volume) for an NSE stock
    or index. Data may be delayed; always report the `trade_date`."""
    s = resolve(symbol)
    try:
        return await deps.provider().get_quote(s)
    except SymbolNotFoundError as exc:
        raise ValueError(f"No data for {s!r}. Use symbol_lookup to find the NSE symbol.") from exc


@mcp.tool()
async def get_ohlcv(
    symbol: str, days: int = 180, interval: Literal["1d", "1wk"] = "1d"
) -> OhlcvSeries:
    """Daily (or weekly) OHLCV bars for the last `days` calendar days (5–3650)."""
    s = resolve(symbol)
    try:
        return await history(s, days, interval)
    except SymbolNotFoundError as exc:
        raise ValueError(f"No data for {s!r}. Use symbol_lookup to find the NSE symbol.") from exc


@mcp.tool()
async def get_index(name: str = "NIFTY 50") -> Quote:
    """Latest level of an Indian index: NIFTY 50, SENSEX or BANK NIFTY."""
    return await deps.provider().get_index(normalize_index(name))


@mcp.tool()
async def get_market_breadth(index: str = "NIFTY 50") -> Breadth:
    """Advances/declines and top movers for index constituents (last two daily closes)."""
    index_name = INDEX_NAMES.get(normalize_index(index), index)
    members = [s.symbol for s in await constituents(index_name)]
    if not members:
        raise ValueError(f"No constituents stored for {index_name}; run the symbol seed.")
    closes, source = await recent_closes(members)
    as_of = max((pts[0].trade_date for pts in closes.values() if pts), default=None)

    movers: list[Mover] = []
    missing: list[str] = []
    for sym in members:
        pts = closes.get(sym, [])
        if len(pts) < 2 or pts[0].trade_date != as_of or not pts[1].close:
            missing.append(sym)
            continue
        cur, prev = pts[0].close, pts[1].close
        movers.append(
            Mover(
                symbol=sym,
                close=round(cur, 2),
                previous_close=round(prev, 2),
                change_pct=round((cur - prev) / prev * 100, 2),
            )
        )
    adv = sum(1 for m in movers if m.change_pct > 0)
    dec = sum(1 for m in movers if m.change_pct < 0)
    ranked = sorted(movers, key=lambda m: m.change_pct, reverse=True)
    prev_dates = [closes[m.symbol][1].trade_date for m in movers]
    return Breadth(
        index=index_name,
        as_of=as_of,
        previous_date=max(prev_dates) if prev_dates else None,
        advances=adv,
        declines=dec,
        unchanged=len(movers) - adv - dec,
        total=len(movers),
        missing=missing,
        advance_decline_ratio=round(adv / dec, 2) if dec else None,
        top_gainers=[m for m in ranked[:5] if m.change_pct > 0],
        top_losers=[m for m in reversed(ranked[-5:]) if m.change_pct < 0],
        source=source,
    )


@mcp.tool()
async def sector_performance(
    index: str = "NIFTY 50", sector: str | None = None
) -> SectorPerformance:
    """Sector-wise performance of index constituents: 1-day, 1-week and 1-month
    close-to-close changes per stock and equal-weighted sector averages. Optionally
    filter to one `sector` (e.g. 'Information Technology')."""
    index_name = INDEX_NAMES.get(normalize_index(index), index)
    members = await constituents(index_name)
    if not members:
        raise ValueError(f"No constituents stored for {index_name}; run the symbol seed.")
    closes, source = await recent_closes([m.symbol for m in members])
    as_of = max((pts[0].trade_date for pts in closes.values() if pts), default=None)

    by_sector: dict[str, list[MemberPerformance]] = {}
    all_perf: list[MemberPerformance] = []
    missing: list[str] = []
    for m in members:
        pts = closes.get(m.symbol, [])
        if len(pts) < 2 or pts[0].trade_date != as_of:
            missing.append(m.symbol)
            continue
        perf = MemberPerformance(
            symbol=m.symbol,
            name=m.name,
            close=round(pts[0].close, 2),
            change_1d_pct=_chg(pts, 1),
            change_1w_pct=_chg(pts, 5),
            change_1m_pct=_chg(pts, 21),
        )
        all_perf.append(perf)
        by_sector.setdefault(m.sector or "Other", []).append(perf)

    sectors = [
        SectorStats(
            sector=name,
            members=sorted(perf, key=lambda p: p.change_1d_pct or 0, reverse=True),
            avg_change_1d_pct=_avg([p.change_1d_pct for p in perf]),
            avg_change_1w_pct=_avg([p.change_1w_pct for p in perf]),
            avg_change_1m_pct=_avg([p.change_1m_pct for p in perf]),
            advances_1d=sum(1 for p in perf if (p.change_1d_pct or 0) > 0),
            declines_1d=sum(1 for p in perf if (p.change_1d_pct or 0) < 0),
        )
        for name, perf in by_sector.items()
    ]
    if sector:
        wanted = sector.lower()
        sectors = [s for s in sectors if wanted in s.sector.lower()] or sectors
    sectors.sort(key=lambda s: s.avg_change_1d_pct or 0, reverse=True)
    return SectorPerformance(
        index=index_name,
        as_of=as_of,
        index_avg_change_1d_pct=_avg([p.change_1d_pct for p in all_perf]),
        index_avg_change_1w_pct=_avg([p.change_1w_pct for p in all_perf]),
        index_avg_change_1m_pct=_avg([p.change_1m_pct for p in all_perf]),
        sectors=sectors,
        missing=missing,
        source=source,
    )


@mcp.tool()
async def symbol_lookup(query: str, limit: int = 5) -> list[SymbolMatch]:
    """Resolve a company name / partial symbol (e.g. 'hdfc', 'Infosys', 'airtel') to NSE
    symbols, best match first. Multiple close scores mean the query is ambiguous."""
    try:
        symbols = await deps.repo().list_symbols()
    except (SQLAlchemyError, OSError) as exc:
        logger.warning(
            "symbol_lookup: DB unavailable, using bundled list", extra={"error": repr(exc)}
        )
        symbols = []
    if not symbols:  # DB not seeded / unreachable: fall back to the bundled NIFTY 50 snapshot
        from app.scripts.seed_symbols import load_local_constituents

        symbols = [SymbolInfo(**c.model_dump()) for c in load_local_constituents()]
    return rank_symbols(query, symbols, limit=max(1, min(limit, 20)))


@mcp.tool()
async def get_global_indices() -> list[GlobalQuote]:
    """Global cues: S&P 500, Nasdaq, Brent crude, gold, USD-INR and US 10Y yield."""
    return await deps.provider().get_global()
