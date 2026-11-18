from datetime import date, timedelta

import pytest

from app.analytics.flows import fii_dii_trend
from app.analytics.indicators import compute_indicators
from app.analytics.levels import pivot_points, support_resistance
from app.providers.base import Bar
from app.repositories.market import FiiDiiRow
from tests.fakes import make_bars


def test_uptrend_indicators_and_signals() -> None:
    snap = compute_indicators("TEST", make_bars(260, drift=0.5, wave=1.0))
    assert snap.bars_used == 260
    assert snap.ema20 and snap.ema50 and snap.ema200
    assert snap.ema20 > snap.ema50 > snap.ema200
    assert snap.signals["price_above_ema200"] is True
    assert snap.signals["ema20_above_ema50"] is True
    assert snap.supertrend_direction == "up"
    assert snap.rsi14 is not None and snap.rsi14 > 50
    assert snap.adx14 is not None and snap.signals["trend_strength"] in ("strong", "weak")
    assert snap.bb_lower < snap.bb_middle < snap.bb_upper  # type: ignore[operator]
    assert snap.volume_vs_avg20 is not None


def test_downtrend_flips_signals() -> None:
    snap = compute_indicators("TEST", make_bars(120, base=300, drift=-1.0, wave=0.5))
    assert snap.ema200 is None  # not enough history: reported as None, never invented
    assert snap.signals["price_above_ema200"] is None
    assert snap.signals["ema20_above_ema50"] is False
    assert snap.supertrend_direction == "down"
    assert snap.rsi14 is not None and snap.rsi14 < 50


def test_indicators_need_history() -> None:
    with pytest.raises(ValueError):
        compute_indicators("TEST", make_bars(1))


def test_pivot_point_formulas() -> None:
    p = pivot_points(Bar(date=date(2026, 11, 17), open=100, high=110, low=90, close=105))
    assert p.pivot == pytest.approx(101.67, abs=0.01)
    assert p.r1 == pytest.approx(113.33, abs=0.01)
    assert p.s1 == pytest.approx(93.33, abs=0.01)
    assert p.r2 == pytest.approx(121.67, abs=0.01)
    assert p.s2 == pytest.approx(81.67, abs=0.01)


def test_support_resistance_brackets_the_close() -> None:
    bars = make_bars(150, drift=0.0, wave=8.0)  # pure oscillation -> repeated swings
    sr = support_resistance("TEST", bars, bars[-1])
    assert sr.supports and sr.resistances
    assert all(lvl.price < sr.close for lvl in sr.supports)
    assert all(lvl.price > sr.close for lvl in sr.resistances)
    assert sr.supports == sorted(sr.supports, key=lambda x: -x.price)
    assert max(lvl.touches for lvl in sr.supports + sr.resistances) > 1  # clustering works


def test_fii_dii_trend_sums_streaks_and_cumulative() -> None:
    d0 = date(2026, 11, 2)
    nets = [(-500, 700), (-300, 400), (200, -100), (-100, 300), (-50, 80)]  # oldest -> newest
    rows = [
        FiiDiiRow(trade_date=d0 + timedelta(days=i), fii_net=f, dii_net=d)
        for i, (f, d) in enumerate(nets)
    ]
    t = fii_dii_trend(rows, days_requested=30)
    assert t.days_available == 5
    assert t.fii_net_total == -750 and t.dii_net_total == 1380
    assert t.fii_streak.direction == "selling" and t.fii_streak.days == 2
    assert t.dii_streak.direction == "buying" and t.dii_streak.days == 2
    assert t.fii_sell_days == 4 and t.fii_buy_days == 1
    assert t.cumulative[0].fii_cumulative == -500 and t.cumulative[-1].fii_cumulative == -750
    assert t.end_date == d0 + timedelta(days=4)


def test_fii_dii_trend_empty() -> None:
    t = fii_dii_trend([], days_requested=10)
    assert t.days_available == 0 and t.fii_streak.direction == "flat" and t.cumulative == []
