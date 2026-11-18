"""Alert monitor (ARQ job, every minute in market hours): load active rules, build market
snapshots once per symbol, evaluate, publish hits, respect cooldowns."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel

from app.alerts.bus import AlertBus, AlertStateStore
from app.alerts.evaluator import Context, Snapshot, evaluate
from app.analytics.indicators import compute_indicators
from app.providers.base import MarketDataProvider, ProviderError
from app.repositories.market import MarketRepository
from app.repositories.users import UserStore
from app.schemas.alert import AlertHit, AlertRecord, DmaCross, FiiNetSell, NewsMention, RsiThreshold

logger = logging.getLogger(__name__)


class MonitorStats(BaseModel):
    rules: int = 0
    evaluated: int = 0
    fired: int = 0
    cooling_down: int = 0
    errors: dict[str, str] = {}


def _in_cooldown(a: AlertRecord, now: datetime) -> bool:
    return bool(a.last_triggered_at) and now - a.last_triggered_at < timedelta(  # type: ignore[operator]
        minutes=a.rule.cooldown_minutes
    )


async def build_context(
    rules: list[AlertRecord],
    provider: MarketDataProvider,
    repo: MarketRepository,
    now: datetime,
    stats: MonitorStats,
) -> Context:
    ctx = Context()
    need_ind = {
        a.rule.symbol for a in rules if isinstance(a.rule.condition, RsiThreshold | DmaCross)
    }
    symbols = {a.rule.symbol for a in rules if a.rule.symbol} - {None}
    sem = asyncio.Semaphore(6)

    async def snap(sym: str) -> None:
        async with sem:
            try:
                q = await provider.get_quote(sym)
                s = Snapshot(symbol=sym, price=q.price, change_pct=q.change_pct)
                if sym in need_ind:
                    series = await provider.get_ohlcv(sym, start=now.date() - timedelta(days=400))
                    ind = compute_indicators(sym, series.bars)
                    s = s.model_copy(
                        update={
                            "rsi14": ind.rsi14,
                            "ema20": ind.ema20,
                            "ema50": ind.ema50,
                            "ema200": ind.ema200,
                        }
                    )
                ctx.snapshots[sym] = s
            except (ProviderError, ValueError) as exc:
                stats.errors[sym] = str(exc)

    await asyncio.gather(*(snap(s) for s in symbols if s))  # type: ignore[arg-type]
    if any(isinstance(a.rule.condition, FiiNetSell) for a in rules):
        try:
            rows = await repo.fii_dii(1)
            ctx.fii_latest = rows[0].model_dump(mode="json") if rows else None
        except Exception as exc:  # noqa: BLE001
            stats.errors["fii_dii"] = repr(exc)
    for a in rules:
        cond = a.rule.condition
        if isinstance(cond, NewsMention) and cond.symbol not in ctx.news:
            try:
                items = await repo.search_news(cond.symbol, None, now - timedelta(days=2), 30)
                ctx.news[cond.symbol] = [i.model_dump(mode="json") for i in items]
            except Exception as exc:  # noqa: BLE001
                stats.errors[f"news:{cond.symbol}"] = repr(exc)
    return ctx


async def run_monitor(
    store: UserStore,
    provider: MarketDataProvider,
    repo: MarketRepository,
    state: AlertStateStore,
    bus: AlertBus,
    now: datetime | None = None,
) -> MonitorStats:
    now = now or datetime.now(UTC)
    stats = MonitorStats()
    rules = await store.active_alerts()
    stats.rules = len(rules)
    live = []
    for a in rules:
        if _in_cooldown(a, now):
            stats.cooling_down += 1
        else:
            live.append(a)
    if not live:
        return stats
    ctx = await build_context(live, provider, repo, now, stats)
    for a in live:
        prev: dict[str, Any] = await state.get(a.id)
        out = evaluate(a.rule.condition, ctx, prev)
        stats.evaluated += 1
        await state.set(a.id, out.state)
        if out.fired:
            stats.fired += 1
            await bus.publish(
                AlertHit(
                    alert_id=a.id,
                    user_id=a.user_id,
                    symbol=a.rule.symbol,
                    rule_type=a.rule.condition.type,
                    message=out.message,
                    value=out.value,
                    triggered_at=now,
                )
            )
            await store.mark_triggered(a.id, now)
    logger.info("alert monitor run", extra=stats.model_dump(exclude={"errors"}))
    return stats
