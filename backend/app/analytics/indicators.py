"""Technical indicators on daily bars (pandas-ta). Pure functions, no I/O."""

import math
from collections.abc import Sequence
from datetime import date
from typing import Literal

import pandas as pd
import pandas_ta as ta
from pydantic import BaseModel

from app.providers.base import Bar


def bars_to_frame(bars: Sequence[Bar]) -> pd.DataFrame:
    df = pd.DataFrame([b.model_dump() for b in bars])
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()
    df = df[~df.index.duplicated(keep="last")]
    df["volume"] = df["volume"].astype("float64")
    return df


def _last(obj: pd.Series | pd.DataFrame | None, col_prefix: str | None = None) -> float | None:
    if obj is None:
        return None
    series = obj
    if isinstance(obj, pd.DataFrame):
        cols = [c for c in obj.columns if str(c).startswith(col_prefix or "")]
        if not cols:
            return None
        series = obj[cols[0]]
    if series.empty:
        return None
    v = series.iloc[-1]
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    return round(float(v), 4)


class IndicatorSnapshot(BaseModel):
    """Latest indicator values. Fields are None when there is not enough history."""

    symbol: str
    as_of: date
    bars_used: int
    close: float
    rsi14: float | None
    macd: float | None
    macd_signal: float | None
    macd_hist: float | None
    ema20: float | None
    ema50: float | None
    ema200: float | None
    adx14: float | None
    plus_di: float | None
    minus_di: float | None
    supertrend: float | None
    supertrend_direction: Literal["up", "down"] | None
    bb_upper: float | None
    bb_middle: float | None
    bb_lower: float | None
    bb_percent_b: float | None
    volume: float | None
    volume_avg20: float | None
    volume_vs_avg20: float | None  # ratio, 1.0 = average
    # Deterministic labels derived from the numbers above (no LLM involved).
    signals: dict[str, str | bool | None]


def compute_indicators(symbol: str, bars: Sequence[Bar]) -> IndicatorSnapshot:
    df = bars_to_frame(bars)
    if len(df) < 2:
        raise ValueError(f"need at least 2 bars to compute indicators, got {len(df)}")
    c, h, lo, v = df["close"], df["high"], df["low"], df["volume"]

    macd = ta.macd(c, fast=12, slow=26, signal=9)
    adx = ta.adx(h, lo, c, length=14)
    st = ta.supertrend(h, lo, c, length=7, multiplier=3.0)
    bb = ta.bbands(c, length=20, std=2.0)
    vol_avg = v.rolling(20).mean()

    close = round(float(c.iloc[-1]), 4)
    ema20 = _last(ta.ema(c, length=20))
    ema50 = _last(ta.ema(c, length=50))
    ema200 = _last(ta.ema(c, length=200)) if len(df) >= 200 else None
    rsi = _last(ta.rsi(c, length=14))
    macd_v, macd_s = _last(macd, "MACD_"), _last(macd, "MACDs_")
    adx_v = _last(adx, "ADX_")
    st_dir = _last(st, "SUPERTd_")
    vol, vol_avg20 = _last(v), _last(vol_avg)

    def above(a: float | None, b: float | None) -> bool | None:
        return None if a is None or b is None else a > b

    rsi_zone = None
    if rsi is not None:
        rsi_zone = "overbought" if rsi >= 70 else "oversold" if rsi <= 30 else "neutral"

    return IndicatorSnapshot(
        symbol=symbol,
        as_of=df.index[-1].date(),
        bars_used=len(df),
        close=close,
        rsi14=rsi,
        macd=macd_v,
        macd_signal=macd_s,
        macd_hist=_last(macd, "MACDh_"),
        ema20=ema20,
        ema50=ema50,
        ema200=ema200,
        adx14=adx_v,
        plus_di=_last(adx, "DMP_"),
        minus_di=_last(adx, "DMN_"),
        supertrend=_last(st, "SUPERT_"),
        supertrend_direction=None if st_dir is None else ("up" if st_dir > 0 else "down"),
        bb_upper=_last(bb, "BBU_"),
        bb_middle=_last(bb, "BBM_"),
        bb_lower=_last(bb, "BBL_"),
        bb_percent_b=_last(bb, "BBP_"),
        volume=vol,
        volume_avg20=vol_avg20,
        volume_vs_avg20=round(vol / vol_avg20, 3) if vol is not None and vol_avg20 else None,
        signals={
            "rsi_zone": rsi_zone,
            "price_above_ema20": above(close, ema20),
            "price_above_ema50": above(close, ema50),
            "price_above_ema200": above(close, ema200),
            "ema20_above_ema50": above(ema20, ema50),
            "ema50_above_ema200": above(ema50, ema200),
            "macd_above_signal": above(macd_v, macd_s),
            "trend_strength": None if adx_v is None else ("strong" if adx_v >= 25 else "weak"),
        },
    )
