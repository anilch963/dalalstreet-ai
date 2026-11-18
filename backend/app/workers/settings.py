"""ARQ worker with IST cron schedules.

Run:  uv run arq app.workers.settings.WorkerSettings
Manual one-off runs: uv run python -m app.scripts.ingest {prices|fii-dii|news|fundamentals|digests}
WORKER_CRON_JOBS='["monitor_alerts_job"]' limits which crons this worker schedules (Azure).
"""

import asyncio
import logging
from typing import Any

import httpx
from arq import cron
from arq.connections import RedisSettings
from arq.cron import CronJob

from app.config import get_settings
from app.core.logging import configure_logging
from app.core.market_calendar import IST, is_trading_day, now_ist
from app.db.session import create_engine, create_sessionmaker
from app.ingest.fii_dii import ingest_fii_dii
from app.ingest.fundamentals import ingest_fundamentals
from app.ingest.news import SymbolTagger, ingest_news
from app.ingest.prices import INDEX_SYMBOLS, ingest_prices
from app.providers import build_provider
from app.providers.fundamentals import YFinanceFundamentals
from app.repositories.market import SqlMarketRepository
from app.repositories.users import SqlUserStore

logger = logging.getLogger(__name__)
WEEKDAYS = {0, 1, 2, 3, 4}  # arq: 0 = Monday


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    ctx["engine"] = create_engine(settings.database_url)
    ctx["repo"] = SqlMarketRepository(create_sessionmaker(ctx["engine"]))
    ctx["provider"] = build_provider()  # uncached: ingestion always wants fresh data
    ctx["fundamentals"] = YFinanceFundamentals()
    ctx["users"] = SqlUserStore(create_sessionmaker(ctx["engine"]))
    from redis.asyncio import Redis

    ctx["redis_client"] = Redis.from_url(settings.redis_url, decode_responses=True)
    ctx["http"] = httpx.AsyncClient(
        timeout=settings.http_timeout_s,
        follow_redirects=True,
        headers={"User-Agent": settings.http_user_agent},
    )
    ctx["nse_http"] = httpx.AsyncClient(
        timeout=settings.http_timeout_s,
        follow_redirects=True,
        headers={"User-Agent": settings.nse_user_agent},
    )


async def shutdown(ctx: dict[str, Any]) -> None:
    await ctx["http"].aclose()
    await ctx["nse_http"].aclose()
    await ctx["redis_client"].aclose()
    await ctx["engine"].dispose()


async def ingest_prices_job(ctx: dict[str, Any], force: bool = False) -> dict[str, Any]:
    today = now_ist().date()
    if not force and not is_trading_day(today):
        return {"status": "skipped", "reason": f"{today} is not a trading day"}
    repo: SqlMarketRepository = ctx["repo"]
    symbols = [s.symbol for s in await repo.list_symbols(index="NIFTY 50")] + list(INDEX_SYMBOLS)
    stats = await ingest_prices(
        ctx["provider"], repo, symbols, today, get_settings().price_backfill_years
    )
    return {"status": "ok", **stats.model_dump()}


async def ingest_fii_dii_job(ctx: dict[str, Any], force: bool = False) -> dict[str, Any]:
    today = now_ist().date()
    if not force and not is_trading_day(today):
        return {"status": "skipped", "reason": f"{today} is not a trading day"}
    return await ingest_fii_dii(ctx["repo"], ctx["nse_http"])


async def ingest_news_job(ctx: dict[str, Any]) -> dict[str, Any]:
    repo: SqlMarketRepository = ctx["repo"]
    tagger = SymbolTagger(await repo.list_symbols())
    stats = await ingest_news(repo, ctx["http"], get_settings().news_feeds, tagger)
    return {"status": "ok", **stats.model_dump()}


async def ingest_fundamentals_job(ctx: dict[str, Any]) -> dict[str, Any]:
    repo: SqlMarketRepository = ctx["repo"]
    symbols = [s.symbol for s in await repo.list_symbols(index="NIFTY 50")]
    stats = await ingest_fundamentals(ctx["fundamentals"], repo, symbols)
    return {"status": "ok", **stats.model_dump()}


async def monitor_alerts_job(ctx: dict[str, Any]) -> dict[str, Any]:
    from app.alerts.bus import RedisAlertBus, RedisAlertState
    from app.alerts.monitor import run_monitor
    from app.core.market_calendar import is_market_open

    if not is_market_open():
        return {"status": "skipped", "reason": "market closed"}
    s = get_settings()
    r = ctx["redis_client"]
    stats = await run_monitor(
        ctx["users"],
        ctx["provider"],
        ctx["repo"],
        RedisAlertState(r),
        RedisAlertBus(r, s.alerts_stream, s.alerts_stream_maxlen),
    )
    return {"status": "ok", **stats.model_dump()}


async def generate_digests_job(ctx: dict[str, Any], force: bool = False) -> dict[str, Any]:
    """Daily AI digest per watchlist stock, after 16:30 IST, cached in Redis."""
    from app.agents.base import AgentDeps
    from app.agents.digest import generate
    from app.llm import openai_llm
    from app.services.digest_cache import DigestCache
    from app.services.mcp_client import get_mcp_client
    from app.services.toolbox import McpToolbox

    if not force and not is_trading_day(now_ist().date()):
        return {"status": "skipped", "reason": "not a trading day"}
    s = get_settings()
    symbols = await ctx["users"].all_watchlist_symbols()
    toolbox = McpToolbox(get_mcp_client(), s.mcp_servers)
    deps = AgentDeps(toolbox=toolbox, llm=openai_llm, agent_timeout_s=60)
    cache = DigestCache(ctx["redis_client"], s.digest_ttl_s)
    done, failed = 0, {}
    sem = asyncio.Semaphore(3)

    async def one(sym: str) -> None:
        nonlocal done
        async with sem:
            try:
                await cache.put(await generate(sym, deps))
                done += 1
            except Exception as exc:  # noqa: BLE001 - one stock must not stop the batch
                failed[sym] = repr(exc)

    try:
        await asyncio.gather(*(one(x) for x in symbols))
    finally:
        await toolbox.aclose()
    return {"status": "ok", "symbols": len(symbols), "generated": done, "failed": failed}


def build_cron_jobs(selected: list[str] | None = None) -> list[CronJob]:
    """All IST crons, or only the named functions (WORKER_CRON_JOBS)."""
    jobs = [
        cron(ingest_prices_job, weekday=WEEKDAYS, hour=16, minute=0, timeout=1800),
        cron(ingest_fii_dii_job, weekday=WEEKDAYS, hour=18, minute=30, timeout=300),
        cron(ingest_news_job, minute=set(range(0, 60, 10)), timeout=300),
        cron(ingest_fundamentals_job, weekday=WEEKDAYS, hour=7, minute=30, timeout=1800),
        # every minute 09:15-15:30 IST (the job itself checks the exact session + holidays)
        cron(
            monitor_alerts_job,
            weekday=WEEKDAYS,
            hour=set(range(9, 16)),
            minute=None,
            timeout=55,
            unique=True,
        ),
        cron(generate_digests_job, weekday=WEEKDAYS, hour=16, minute=35, timeout=1800),
    ]
    if selected is None:
        return jobs
    known = {j.coroutine.__name__ for j in jobs}
    unknown = set(selected) - known
    if unknown:
        raise ValueError(f"unknown WORKER_CRON_JOBS {sorted(unknown)}; known: {sorted(known)}")
    return [j for j in jobs if j.coroutine.__name__ in selected]


class WorkerSettings:
    functions = [
        ingest_prices_job,
        ingest_fii_dii_job,
        ingest_news_job,
        ingest_fundamentals_job,
        monitor_alerts_job,
        generate_digests_job,
    ]
    cron_jobs = build_cron_jobs(get_settings().worker_cron_jobs)
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    timezone = IST
    max_jobs = 4
