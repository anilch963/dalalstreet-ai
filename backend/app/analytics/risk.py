"""Volatility, beta and drawdown from daily bars (pure functions)."""

import math
from collections.abc import Sequence
from datetime import date
from statistics import mean, pstdev

from pydantic import BaseModel

from app.providers.base import Bar

TRADING_DAYS = 252


class RiskMetrics(BaseModel):
    symbol: str
    as_of: date
    volatility_20d_annualized_pct: float | None
    volatility_1y_annualized_pct: float | None
    beta_vs_nifty_1y: float | None
    correlation_vs_nifty_1y: float | None
    max_drawdown_1y_pct: float | None
    observations: int


def _returns(closes: Sequence[float]) -> list[float]:
    return [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes)) if closes[i - 1]]


def annualized_vol(returns: Sequence[float]) -> float | None:
    if len(returns) < 2:
        return None
    return round(pstdev(returns) * math.sqrt(TRADING_DAYS) * 100, 2)


def beta_corr(stock: Sequence[float], market: Sequence[float]) -> tuple[float | None, float | None]:
    n = min(len(stock), len(market))
    if n < 20:
        return None, None
    s, m = stock[-n:], market[-n:]
    ms, mm = mean(s), mean(m)
    cov = sum((a - ms) * (b - mm) for a, b in zip(s, m, strict=True)) / n
    var_m = sum((b - mm) ** 2 for b in m) / n
    var_s = sum((a - ms) ** 2 for a in s) / n
    if var_m == 0 or var_s == 0:
        return None, None
    return round(cov / var_m, 3), round(cov / math.sqrt(var_m * var_s), 3)


def max_drawdown(closes: Sequence[float]) -> float | None:
    if len(closes) < 2:
        return None
    peak, worst = closes[0], 0.0
    for c in closes:
        peak = max(peak, c)
        worst = min(worst, c / peak - 1)
    return round(worst * 100, 2)


def risk_metrics(symbol: str, bars: Sequence[Bar], index_bars: Sequence[Bar]) -> RiskMetrics:
    if len(bars) < 21:
        raise ValueError(f"need at least 21 bars, got {len(bars)}")
    closes = [b.close for b in bars][-TRADING_DAYS - 1 :]
    rets = _returns(closes)
    # align stock and index returns on common dates
    idx = {b.date: b.close for b in index_bars}
    common = [b for b in bars[-TRADING_DAYS - 1 :] if b.date in idx]
    s_rets = _returns([b.close for b in common])
    m_rets = _returns([idx[b.date] for b in common])
    beta, corr = beta_corr(s_rets, m_rets)
    return RiskMetrics(
        symbol=symbol,
        as_of=bars[-1].date,
        volatility_20d_annualized_pct=annualized_vol(rets[-20:]),
        volatility_1y_annualized_pct=annualized_vol(rets),
        beta_vs_nifty_1y=beta,
        correlation_vs_nifty_1y=corr,
        max_drawdown_1y_pct=max_drawdown(closes),
        observations=len(rets),
    )
