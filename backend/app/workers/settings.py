"""ARQ worker with IST cron schedules.

Run:  uv run arq app.workers.settings.WorkerSettings
Manual one-off runs without Redis: uv run python -m app.scripts.ingest {prices|fii-dii|news}
"""

import logging
from typing import Any

import httpx
from arq import cron
from arq.connections import RedisSettings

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

logger = logging.getLogger(__name__)
WEEKDAYS = {0, 1, 2, 3, 4}  # arq: 0 = Monday


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    ctx["engine"] = create_engine(settings.database_url)
    ctx["repo"] = SqlMarketRepository(create_sessionmaker(ctx["engine"]))
    ctx["provider"] = build_provider()  # uncached: ingestion always wants fresh data
    ctx["fundamentals"] = YFinanceFundamentals()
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


class WorkerSettings:
    functions = [ingest_prices_job, ingest_fii_dii_job, ingest_news_job, ingest_fundamentals_job]
    cron_jobs = [
        cron(ingest_prices_job, weekday=WEEKDAYS, hour=16, minute=0, timeout=1800),
        cron(ingest_fii_dii_job, weekday=WEEKDAYS, hour=18, minute=30, timeout=300),
        cron(ingest_news_job, minute=set(range(0, 60, 10)), timeout=300),
        cron(ingest_fundamentals_job, weekday=WEEKDAYS, hour=7, minute=30, timeout=1800),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    timezone = IST
    max_jobs = 4
