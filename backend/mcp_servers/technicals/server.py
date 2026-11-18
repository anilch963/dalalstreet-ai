"""technicals-mcp (port 8102): indicators and support/resistance from daily bars."""

from datetime import timedelta

from app.analytics.indicators import IndicatorSnapshot
from app.analytics.indicators import compute_indicators as _compute
from app.analytics.levels import SupportResistance
from app.analytics.levels import support_resistance as _levels
from app.analytics.risk import RiskMetrics
from app.analytics.risk import risk_metrics as _risk
from app.core.market_calendar import is_market_open, now_ist
from app.providers.base import Bar, SymbolNotFoundError
from mcp_servers.common import create_server, deps
from mcp_servers.market_data.server import resolve

mcp = create_server(
    "technicals",
    "Technical analysis on daily NSE bars: RSI14, MACD(12,26,9), EMA20/50/200, ADX14, "
    "Supertrend(7,3), Bollinger(20,2), volume vs 20-day average, pivots and swing levels.",
)


async def _bars(symbol: str, lookback_days: int) -> tuple[str, list[Bar]]:
    s = resolve(symbol)
    start = now_ist().date() - timedelta(days=lookback_days)
    try:
        series = await deps.provider().get_ohlcv(s, start=start)
    except SymbolNotFoundError as exc:
        raise ValueError(f"No data for {s!r}. Use symbol_lookup to find the NSE symbol.") from exc
    return s, series.bars


@mcp.tool()
async def compute_indicators(symbol: str, lookback_days: int = 450) -> IndicatorSnapshot:
    """Latest indicator values plus deterministic signal labels (RSI zone, EMA stack,
    MACD vs signal, ADX trend strength). EMA200 needs ~200 trading days of history."""
    s, bars = await _bars(symbol, max(60, min(lookback_days, 3650)))
    return _compute(s, bars)


@mcp.tool()
async def support_resistance(
    symbol: str, lookback_days: int = 180, swing_window: int = 5
) -> SupportResistance:
    """Classic floor pivots (from the last completed session) and up to 3 nearest
    support/resistance levels from clustered swing highs/lows."""
    s, bars = await _bars(symbol, max(30, min(lookback_days, 1500)))
    if not bars:
        raise ValueError(f"No bars for {s!r}")
    # During market hours today's bar is still forming: base pivots on the prior session.
    partial = bars[-1].date == now_ist().date() and is_market_open()
    pivot_bar = bars[-2] if partial and len(bars) > 1 else bars[-1]
    return _levels(s, bars, pivot_bar, window=max(2, min(swing_window, 20)))


@mcp.tool()
async def risk_metrics(symbol: str) -> RiskMetrics:
    """Risk statistics from ~1 year of daily closes: 20-day and 1-year annualised
    volatility (%), beta and correlation vs NIFTY 50, and 1-year max drawdown (%)."""
    s, bars = await _bars(symbol, 400)
    try:
        idx = await deps.provider().get_ohlcv(
            "NIFTY50", start=bars[0].date if bars else now_ist().date()
        )
    except SymbolNotFoundError as exc:
        raise ValueError("NIFTY 50 history unavailable for beta") from exc
    return _risk(s, bars, idx.bars)
