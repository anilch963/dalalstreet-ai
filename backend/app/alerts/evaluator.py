"""Pure alert-condition evaluation. Crossing conditions need the previous observation,
kept in a per-rule state dict, so an alert fires when a level is CROSSED — not on every
check while the price stays beyond it, and not at creation if already beyond it."""

from datetime import date
from typing import Any

from pydantic import BaseModel

from app.schemas.alert import (
    AlertCondition,
    DmaCross,
    FiiNetSell,
    NewsMention,
    PctMove,
    PriceCross,
    RsiThreshold,
)


class Snapshot(BaseModel):
    """Market state for one symbol at check time (values from data tools)."""

    symbol: str
    price: float | None = None
    change_pct: float | None = None
    rsi14: float | None = None
    ema20: float | None = None
    ema50: float | None = None
    ema200: float | None = None


class Context(BaseModel):
    snapshots: dict[str, Snapshot] = {}
    fii_latest: dict[str, Any] | None = None  # {"trade_date": ..., "fii_net": ...}
    news: dict[str, list[dict[str, Any]]] = {}  # symbol -> items (newest first)


class Outcome(BaseModel):
    fired: bool
    message: str = ""
    value: float | None = None
    state: dict[str, Any] = {}


def _cross(prev: float | None, cur: float, level: float, direction: str) -> bool:
    if prev is None:
        return False
    return prev < level <= cur if direction == "above" else prev > level >= cur


def evaluate(cond: AlertCondition, ctx: Context, state: dict[str, Any]) -> Outcome:
    if isinstance(cond, FiiNetSell):
        row = ctx.fii_latest
        if not row or row.get("fii_net") is None:
            return Outcome(fired=False, state=state)
        d = str(row["trade_date"])
        fired = d != state.get("last_date") and row["fii_net"] <= -cond.threshold_cr
        sold = abs(row["fii_net"])
        msg = f"FIIs net sold ₹{sold:,.0f} cr on {d} (alert ≥ ₹{cond.threshold_cr:,.0f} cr)"
        return Outcome(fired=fired, message=msg, value=row["fii_net"], state={"last_date": d})

    if isinstance(cond, NewsMention):
        items = ctx.news.get(cond.symbol, [])
        seen = set(state.get("seen", []))
        kw = [k.lower() for k in cond.keywords]
        new = [
            i
            for i in items
            if i["url_hash"] not in seen
            and all(k in f"{i['title']} {i.get('summary') or ''}".lower() for k in kw)
        ]
        new_state = {"seen": list(seen | {i["url_hash"] for i in items})[-200:]}
        if "seen" not in state:  # first run: baseline, do not alert on old news
            return Outcome(fired=False, state=new_state)
        if not new:
            return Outcome(fired=False, state=new_state)
        return Outcome(
            fired=True, message=f"{cond.symbol} in the news: {new[0]['title']}", state=new_state
        )

    snap = ctx.snapshots.get(cond.symbol)
    if snap is None:
        return Outcome(fired=False, state=state)

    if isinstance(cond, PriceCross):
        if snap.price is None:
            return Outcome(fired=False, state=state)
        fired = _cross(state.get("prev"), snap.price, cond.level, cond.direction)
        return Outcome(
            fired=fired,
            message=f"{cond.symbol} crossed {cond.direction} ₹{cond.level:,.2f} "
            f"(now ₹{snap.price:,.2f})",
            value=snap.price,
            state={"prev": snap.price},
        )

    if isinstance(cond, PctMove):
        c = snap.change_pct
        if c is None:
            return Outcome(fired=False, state=state)
        hit = (
            c >= cond.threshold_pct
            if cond.direction == "up"
            else (
                c <= -cond.threshold_pct
                if cond.direction == "down"
                else abs(c) >= cond.threshold_pct
            )
        )
        today = date.today().isoformat()
        fired = hit and state.get("fired_on") != today  # at most once per day
        return Outcome(
            fired=fired,
            message=f"{cond.symbol} moved {c:+.2f}% today "
            f"(alert at {cond.threshold_pct}% {cond.direction})",
            value=c,
            state={"fired_on": today} if fired else state,
        )

    if isinstance(cond, RsiThreshold):
        if snap.rsi14 is None:
            return Outcome(fired=False, state=state)
        fired = _cross(state.get("prev"), snap.rsi14, cond.level, cond.direction)
        return Outcome(
            fired=fired,
            message=f"{cond.symbol} RSI14 crossed {cond.direction} {cond.level:g} "
            f"(now {snap.rsi14:.1f})",
            value=snap.rsi14,
            state={"prev": snap.rsi14},
        )

    if isinstance(cond, DmaCross):
        ma = getattr(snap, f"ema{cond.period}")
        if ma is None or snap.price is None:
            return Outcome(fired=False, state=state)
        diff = snap.price - ma
        fired = _cross(state.get("prev"), diff, 0.0, cond.direction)
        return Outcome(
            fired=fired,
            message=f"{cond.symbol} crossed {cond.direction} its {cond.period}-day EMA "
            f"(price ₹{snap.price:,.2f}, EMA ₹{ma:,.2f})",
            value=snap.price,
            state={"prev": diff},
        )
    return Outcome(fired=False, state=state)
