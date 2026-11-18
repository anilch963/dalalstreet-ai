"""Technical-signal backtest on NIFTY 50 constituents (educational, not advice).

For each signal, measures forward returns after the signal day versus the unconditional
forward return over the same stocks and period ("baseline"). Signals use the same
indicator code as the technicals MCP server (pandas-ta).

    cd backend && uv run python ../evals/backtest_signals.py [--years 3] [--limit 50]

Writes evals/results/backtest.json and prints a table.
"""

import argparse
import asyncio
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from statistics import mean
from typing import Any

import pandas as pd
import pandas_ta as ta

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.analytics.indicators import bars_to_frame  # noqa: E402
from app.providers.base import ProviderError  # noqa: E402
from app.providers.yfinance_provider import YFinanceProvider  # noqa: E402
from app.scripts.seed_symbols import load_local_constituents  # noqa: E402

HORIZONS = (5, 20)


def signals(df: pd.DataFrame) -> dict[str, pd.Series]:
    c, h, lo = df["close"], df["high"], df["low"]
    ema20, ema50, ema200 = ta.ema(c, length=20), ta.ema(c, length=50), ta.ema(c, length=200)
    rsi = ta.rsi(c, length=14)
    st = ta.supertrend(h, lo, c, length=7, multiplier=3.0)
    st_dir = st[[x for x in st.columns if x.startswith("SUPERTd_")][0]]
    macd = ta.macd(c)
    m, s = macd.iloc[:, 0], macd.iloc[:, 2]

    def cross_up(a: pd.Series, b: pd.Series) -> pd.Series:
        return (a > b) & (a.shift(1) <= b.shift(1))

    return {
        "ema20_cross_above_ema50": cross_up(ema20, ema50),
        "price_cross_above_ema200": cross_up(c, ema200),
        "rsi14_cross_below_30": (rsi < 30) & (rsi.shift(1) >= 30),
        "rsi14_cross_above_70": (rsi > 70) & (rsi.shift(1) <= 70),
        "supertrend_flip_up": (st_dir > 0) & (st_dir.shift(1) < 0),
        "supertrend_flip_down": (st_dir < 0) & (st_dir.shift(1) > 0),
        "macd_cross_above_signal": cross_up(m, s),
    }


async def load(provider: YFinanceProvider, symbol: str, years: int) -> pd.DataFrame | None:
    try:
        series = await provider.get_ohlcv(symbol, start=date.today() - timedelta(days=365 * years))
    except ProviderError:
        return None
    df = bars_to_frame(series.bars)
    return df if len(df) > 260 else None


async def main(years: int, limit: int) -> None:
    provider = YFinanceProvider()
    symbols = [c.symbol for c in load_local_constituents()][:limit]
    sem = asyncio.Semaphore(6)

    async def fetch(sym: str) -> tuple[str, pd.DataFrame | None]:
        async with sem:
            return sym, await load(provider, sym, years)

    frames = dict(await asyncio.gather(*(fetch(s) for s in symbols)))
    events: dict[str, dict[int, list[float]]] = {}
    baseline: dict[int, list[float]] = {h: [] for h in HORIZONS}
    for sym, df in frames.items():
        if df is None:
            continue
        fwd = {h: (df["close"].shift(-h) / df["close"] - 1) * 100 for h in HORIZONS}
        valid = df.index[200:-max(HORIZONS)]  # warm-up for EMA200; need forward window
        for h in HORIZONS:
            baseline[h] += fwd[h].loc[valid].dropna().tolist()
        for name, mask in signals(df).items():
            days = mask.loc[valid]
            for h in HORIZONS:
                events.setdefault(name, {}).setdefault(h, []).extend(
                    fwd[h].loc[days[days].index].dropna().tolist()
                )
    rows: list[dict[str, Any]] = []
    for name, by_h in events.items():
        row: dict[str, Any] = {"signal": name, "events": len(by_h[HORIZONS[0]])}
        for h in HORIZONS:
            r = by_h[h]
            row[f"avg_fwd_{h}d_pct"] = round(mean(r), 3) if r else None
            row[f"hit_rate_{h}d"] = round(sum(x > 0 for x in r) / len(r), 3) if r else None
            row[f"edge_vs_base_{h}d_pct"] = round(mean(r) - mean(baseline[h]), 3) if r else None
        rows.append(row)
    base = {f"avg_fwd_{h}d_pct": round(mean(baseline[h]), 3) for h in HORIZONS}
    base |= {f"hit_rate_{h}d": round(sum(x > 0 for x in baseline[h]) / len(baseline[h]), 3)
             for h in HORIZONS}
    out = {"years": years, "symbols": sum(df is not None for df in frames.values()),
           "baseline": base, "signals": rows,
           "note": "Historical, in-sample, no costs/slippage. Educational only; not advice."}
    path = Path(__file__).parent / "results" / "backtest.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(out, indent=2))
    print(f"\nNIFTY 50 technical-signal backtest — {out['symbols']} stocks, {years}y\n")
    hdr = f"{'signal':<26}{'events':>8}{'fwd5d%':>9}{'hit5d':>7}{'edge5d':>8}{'fwd20d%':>9}{'hit20d':>8}{'edge20d':>9}"
    print(hdr)
    print("-" * len(hdr))
    print(f"{'baseline (all days)':<26}{'':>8}{base['avg_fwd_5d_pct']:>9}{base['hit_rate_5d']:>7}"
          f"{'':>8}{base['avg_fwd_20d_pct']:>9}{base['hit_rate_20d']:>8}")
    for r in sorted(rows, key=lambda r: -(r["edge_vs_base_20d_pct"] or -99)):
        print(f"{r['signal']:<26}{r['events']:>8}{r['avg_fwd_5d_pct']:>9}{r['hit_rate_5d']:>7}"
              f"{r['edge_vs_base_5d_pct']:>8}{r['avg_fwd_20d_pct']:>9}{r['hit_rate_20d']:>8}"
              f"{r['edge_vs_base_20d_pct']:>9}")
    print(f"\n{out['note']}\nSaved {path}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--years", type=int, default=3)
    p.add_argument("--limit", type=int, default=50)
    a = p.parse_args()
    asyncio.run(main(a.years, a.limit))
