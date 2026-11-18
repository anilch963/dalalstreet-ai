"""Support / resistance: classic floor pivots + clustered swing highs/lows."""

from collections.abc import Sequence
from datetime import date

from pydantic import BaseModel

from app.providers.base import Bar


class PivotLevels(BaseModel):
    basis_date: date  # the completed session the pivots are computed from
    pivot: float
    r1: float
    r2: float
    r3: float
    s1: float
    s2: float
    s3: float


class Level(BaseModel):
    price: float
    kind: str  # "support" | "resistance"
    touches: int
    last_touched: date
    distance_pct: float  # from latest close; negative = below


class SupportResistance(BaseModel):
    symbol: str
    as_of: date
    close: float
    pivots: PivotLevels
    supports: list[Level]
    resistances: list[Level]


def pivot_points(bar: Bar) -> PivotLevels:
    h, lo, c = bar.high, bar.low, bar.close
    p = (h + lo + c) / 3
    r = lambda x: round(x, 2)  # noqa: E731
    return PivotLevels(
        basis_date=bar.date,
        pivot=r(p),
        r1=r(2 * p - lo),
        s1=r(2 * p - h),
        r2=r(p + (h - lo)),
        s2=r(p - (h - lo)),
        r3=r(h + 2 * (p - lo)),
        s3=r(lo - 2 * (h - p)),
    )


def swing_points(bars: Sequence[Bar], window: int = 5) -> list[tuple[date, float, str]]:
    """Bars whose high (low) is the max (min) of `window` bars on each side."""
    out: list[tuple[date, float, str]] = []
    for i in range(window, len(bars) - window):
        seg = bars[i - window : i + window + 1]
        if bars[i].high == max(b.high for b in seg):
            out.append((bars[i].date, bars[i].high, "high"))
        if bars[i].low == min(b.low for b in seg):
            out.append((bars[i].date, bars[i].low, "low"))
    return out


def cluster_levels(
    points: list[tuple[date, float, str]], tolerance_pct: float = 1.5
) -> list[tuple[float, int, date]]:
    """Merge nearby swing prices into levels: (mean price, touches, last date)."""
    clusters: list[list[tuple[date, float]]] = []
    for d, price, _ in sorted(points, key=lambda p: p[1]):
        if clusters:
            ref = sum(p for _, p in clusters[-1]) / len(clusters[-1])
            if abs(price - ref) / ref * 100 <= tolerance_pct:
                clusters[-1].append((d, price))
                continue
        clusters.append([(d, price)])
    return [(sum(p for _, p in c) / len(c), len(c), max(d for d, _ in c)) for c in clusters]


def support_resistance(
    symbol: str,
    bars: Sequence[Bar],
    pivot_bar: Bar,
    window: int = 5,
    max_levels: int = 3,
) -> SupportResistance:
    if len(bars) < 2 * window + 1:
        raise ValueError(f"need at least {2 * window + 1} bars, got {len(bars)}")
    close = bars[-1].close
    levels = cluster_levels(swing_points(bars, window))

    def mk(price: float, touches: int, last: date, kind: str) -> Level:
        return Level(
            price=round(price, 2),
            kind=kind,
            touches=touches,
            last_touched=last,
            distance_pct=round((price - close) / close * 100, 2),
        )

    supports = sorted(
        (mk(p, t, d, "support") for p, t, d in levels if p < close),
        key=lambda x: -x.price,
    )[:max_levels]
    resistances = sorted(
        (mk(p, t, d, "resistance") for p, t, d in levels if p > close),
        key=lambda x: x.price,
    )[:max_levels]
    return SupportResistance(
        symbol=symbol,
        as_of=bars[-1].date,
        close=round(close, 2),
        pivots=pivot_points(pivot_bar),
        supports=supports,
        resistances=resistances,
    )
