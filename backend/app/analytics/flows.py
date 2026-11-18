"""FII/DII flow aggregation. Values in ₹ crore."""

from collections.abc import Sequence
from datetime import date
from typing import Literal

from pydantic import BaseModel

from app.repositories.market import FiiDiiRow


class Streak(BaseModel):
    direction: Literal["buying", "selling", "flat"]
    days: int


class CumulativePoint(BaseModel):
    trade_date: date
    fii_cumulative: float
    dii_cumulative: float


class FlowTrend(BaseModel):
    days_requested: int
    days_available: int
    start_date: date | None
    end_date: date | None
    fii_net_total: float
    dii_net_total: float
    fii_net_5d: float
    dii_net_5d: float
    fii_net_20d: float
    dii_net_20d: float
    fii_buy_days: int
    fii_sell_days: int
    dii_buy_days: int
    dii_sell_days: int
    fii_streak: Streak
    dii_streak: Streak
    cumulative: list[CumulativePoint]
    unit: str = "INR crore"


def _streak(values: list[float]) -> Streak:
    """values newest-first."""
    if not values or values[0] == 0:
        return Streak(direction="flat", days=0)
    sign = values[0] > 0
    n = 0
    for v in values:
        if (v > 0) != sign or v == 0:
            break
        n += 1
    return Streak(direction="buying" if sign else "selling", days=n)


def fii_dii_trend(rows: Sequence[FiiDiiRow], days_requested: int) -> FlowTrend:
    newest_first = sorted(rows, key=lambda r: r.trade_date, reverse=True)
    fii = [r.fii_net or 0.0 for r in newest_first]
    dii = [r.dii_net or 0.0 for r in newest_first]

    cumulative: list[CumulativePoint] = []
    fc = dc = 0.0
    for r in reversed(newest_first):
        fc += r.fii_net or 0.0
        dc += r.dii_net or 0.0
        cumulative.append(
            CumulativePoint(
                trade_date=r.trade_date, fii_cumulative=round(fc, 2), dii_cumulative=round(dc, 2)
            )
        )

    r2 = lambda x: round(x, 2)  # noqa: E731
    return FlowTrend(
        days_requested=days_requested,
        days_available=len(newest_first),
        start_date=newest_first[-1].trade_date if newest_first else None,
        end_date=newest_first[0].trade_date if newest_first else None,
        fii_net_total=r2(sum(fii)),
        dii_net_total=r2(sum(dii)),
        fii_net_5d=r2(sum(fii[:5])),
        dii_net_5d=r2(sum(dii[:5])),
        fii_net_20d=r2(sum(fii[:20])),
        dii_net_20d=r2(sum(dii[:20])),
        fii_buy_days=sum(1 for v in fii if v > 0),
        fii_sell_days=sum(1 for v in fii if v < 0),
        dii_buy_days=sum(1 for v in dii if v > 0),
        dii_sell_days=sum(1 for v in dii if v < 0),
        fii_streak=_streak(fii),
        dii_streak=_streak(dii),
        cumulative=cumulative,
    )
