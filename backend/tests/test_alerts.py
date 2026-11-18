import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from app.alerts.bus import InMemoryAlertBus, InMemoryAlertState
from app.alerts.evaluator import Context, Snapshot, evaluate
from app.alerts.monitor import run_monitor
from app.repositories.market import FiiDiiRow
from app.schemas.alert import AlertRuleSpec, PriceCross
from tests.fakes import FakeProvider, InMemoryRepo, make_bars
from tests.user_fakes import InMemoryUserStore


def rule(cond: dict[str, Any], cooldown: int = 1440) -> AlertRuleSpec:
    return AlertRuleSpec.model_validate(
        {"condition": cond, "description": "d", "cooldown_minutes": cooldown}
    )


# --- schema ---------------------------------------------------------------------------


def test_rule_validation_and_symbol_normalisation() -> None:
    r = rule({"type": "price_cross", "symbol": "tcs.ns", "level": 4000, "direction": "above"})
    assert isinstance(r.condition, PriceCross) and r.symbol == "TCS"
    with pytest.raises(ValidationError):
        rule({"type": "price_cross", "symbol": "TCS", "level": -5, "direction": "above"})
    with pytest.raises(ValidationError):
        rule({"type": "rsi", "symbol": "TCS", "level": 150, "direction": "below"})
    with pytest.raises(ValidationError):
        rule({"type": "dma_cross", "symbol": "TCS", "period": 30, "direction": "above"})
    assert rule({"type": "fii_net_sell", "threshold_cr": 5000}).symbol is None


# --- evaluator --------------------------------------------------------------------------


def ctx(**snap: Any) -> Context:
    return Context(snapshots={"TCS": Snapshot(symbol="TCS", **snap)})


def test_price_cross_fires_only_on_crossing() -> None:
    c = rule(
        {"type": "price_cross", "symbol": "TCS", "level": 4000, "direction": "above"}
    ).condition
    first = evaluate(c, ctx(price=4100), {})
    assert not first.fired  # already above at creation: no alert
    below = evaluate(c, ctx(price=3990), first.state)
    cross = evaluate(c, ctx(price=4010), below.state)
    assert not below.fired and cross.fired and "crossed above ₹4,000.00" in cross.message
    assert not evaluate(c, ctx(price=4020), cross.state).fired  # stays above: no repeat


def test_pct_move_rsi_and_dma() -> None:
    pm = rule({"type": "pct_move", "symbol": "TCS", "threshold_pct": 3, "direction": "down"})
    hit = evaluate(pm.condition, ctx(change_pct=-3.4), {})
    assert hit.fired and not evaluate(pm.condition, ctx(change_pct=-4), hit.state).fired  # 1/day
    assert not evaluate(pm.condition, ctx(change_pct=3.5), {}).fired
    rsi = rule({"type": "rsi", "symbol": "TCS", "level": 30, "direction": "below"}).condition
    assert evaluate(rsi, ctx(rsi14=28), {"prev": 31}).fired
    dma = rule(
        {"type": "dma_cross", "symbol": "TCS", "period": 200, "direction": "below"}
    ).condition
    assert evaluate(dma, ctx(price=99, ema200=100), {"prev": 1.0}).fired
    assert not evaluate(dma, ctx(price=None, ema200=100), {}).fired


def test_fii_and_news_conditions() -> None:
    fii = rule({"type": "fii_net_sell", "threshold_cr": 3000}).condition
    c = Context(fii_latest={"trade_date": "2026-11-18", "fii_net": -3500.0})
    out = evaluate(fii, c, {})
    assert out.fired and "₹3,500 cr" in out.message
    assert not evaluate(fii, c, out.state).fired  # same day reported once
    news = rule({"type": "news", "symbol": "TCS", "keywords": ["deal"]}).condition
    item = {"url_hash": "a", "title": "TCS wins deal", "summary": ""}
    base = evaluate(news, Context(news={"TCS": [item]}), {})
    assert not base.fired  # baseline on first run
    new = {"url_hash": "b", "title": "TCS bags large deal", "summary": ""}
    assert evaluate(news, Context(news={"TCS": [new, item]}), base.state).fired


# --- monitor -----------------------------------------------------------------------------


async def test_monitor_publishes_hits_and_respects_cooldown() -> None:
    store, uid = InMemoryUserStore(), uuid.uuid4()
    bars = make_bars(260, start=date.today() - timedelta(days=380))
    provider = FakeProvider({"TCS": bars})
    last, prev = bars[-1].close, bars[-2].close
    a = await store.create_alert(
        uid,
        rule(
            {
                "type": "price_cross",
                "symbol": "TCS",
                "level": round((last + prev) / 2, 2),
                "direction": "above" if last > prev else "below",
            }
        ),
    )
    await store.create_alert(uid, rule({"type": "fii_net_sell", "threshold_cr": 100}))
    await store.create_alert(
        uid, rule({"type": "rsi", "symbol": "TCS", "level": 99, "direction": "above"})
    )
    repo = InMemoryRepo(fii_dii_rows=[FiiDiiRow(trade_date=date(2026, 11, 18), fii_net=-500)])
    state, bus = InMemoryAlertState(), InMemoryAlertBus()
    state.data[a.id] = {"prev": prev}  # the previous check saw the previous close
    now = datetime.now(UTC)
    stats = await run_monitor(store, provider, repo, state, bus, now)
    assert stats.rules == 3 and stats.evaluated == 3 and stats.fired == 2
    assert {h.rule_type for h in bus.published} == {"price_cross", "fii_net_sell"}
    assert store.alerts[a.id].last_triggered_at == now
    again = await run_monitor(store, provider, repo, state, bus, now + timedelta(minutes=1))
    assert again.cooling_down == 2 and again.fired == 0


async def test_in_memory_bus_routes_by_user() -> None:
    import asyncio

    from app.schemas.alert import AlertHit

    bus = InMemoryAlertBus()
    got: list[Any] = []

    async def listen() -> None:
        async for hit in bus.listen("u1", block_ms=50):
            got.append(hit)
            if len(got) >= 2:
                break

    task = asyncio.create_task(listen())
    await asyncio.sleep(0)
    now = datetime.now(UTC)
    await bus.publish(
        AlertHit(alert_id=1, user_id="u2", symbol="X", rule_type="t", message="m", triggered_at=now)
    )
    await bus.publish(
        AlertHit(alert_id=2, user_id="u1", symbol="X", rule_type="t", message="m", triggered_at=now)
    )
    await asyncio.wait_for(task, 2)
    assert [g.alert_id if g else None for g in got] == [2, None] or got[0].alert_id == 2
