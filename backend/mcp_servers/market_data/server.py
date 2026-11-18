"""market-data-mcp (port 8101): quotes, OHLCV, indices, breadth, symbol lookup, global cues."""

import logging
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from app.core.market_calendar import now_ist
from app.providers.base import (
    GlobalQuote,
    OhlcvSeries,
    Quote,
    SymbolNotFoundError,
    normalize_index,
    normalize_symbol,
)
from app.repositories.market import SymbolInfo
from app.services.symbol_search import SymbolMatch, rank_symbols
from mcp_servers.common import create_server, db_tool, deps

logger = logging.getLogger(__name__)

mcp = create_server(
    "market_data",
    "Indian market data. Symbols are canonical NSE symbols (e.g. RELIANCE, TCS, M&M) or "
    "index names (NIFTY 50, SENSEX, BANK NIFTY). Use symbol_lookup when unsure of a symbol.",
)


def resolve(symbol: str) -> str:
    """Index alias -> index code, otherwise canonical NSE symbol."""
    try:
        return normalize_index(symbol)
    except ValueError:
        return normalize_symbol(symbol)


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
    source: str = "eod_ohlcv_db"
    note: str = "Computed from the last two stored daily closes (EOD), not intraday."


@mcp.tool()
async def get_quote(symbol: str) -> Quote:
    """Latest quote (price, previous close, change %, day range, volume) for an NSE stock
    or index. Data may be delayed; always report the `as_of` timestamp."""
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
    days = max(5, min(days, 3650))
    start = now_ist().date() - timedelta(days=days)
    try:
        return await deps.provider().get_ohlcv(s, start=start, interval=interval)
    except SymbolNotFoundError as exc:
        raise ValueError(f"No data for {s!r}. Use symbol_lookup to find the NSE symbol.") from exc


@mcp.tool()
async def get_index(name: str = "NIFTY 50") -> Quote:
    """Latest level of an Indian index: NIFTY 50, SENSEX or BANK NIFTY."""
    return await deps.provider().get_index(normalize_index(name))


@mcp.tool()
@db_tool
async def get_market_breadth(index: str = "NIFTY 50") -> Breadth:
    """Advances/declines and top movers for index constituents, from stored EOD closes."""
    code = normalize_index(index)
    index_name = {"NIFTY50": "NIFTY 50"}.get(code, code)
    repo = deps.repo()
    members = [s.symbol for s in await repo.list_symbols(index=index_name)]
    if not members:
        raise ValueError(f"No constituents stored for {index_name}; run the symbol seed.")
    closes = await repo.latest_closes(members, n=2)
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
