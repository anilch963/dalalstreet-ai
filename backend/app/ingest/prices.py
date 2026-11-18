"""EOD price ingestion with automatic 2-year backfill for symbols with no history."""

import asyncio
import logging
from collections.abc import Sequence
from datetime import date, timedelta

from pydantic import BaseModel

from app.providers.base import MarketDataProvider, ProviderError
from app.repositories.market import MarketRepository

logger = logging.getLogger(__name__)

INDEX_SYMBOLS = ("NIFTY50", "SENSEX", "BANKNIFTY")
OVERLAP_DAYS = 5  # re-fetch a few days so late corrections overwrite stale bars


class PriceIngestStats(BaseModel):
    symbols: int = 0
    ok: int = 0
    failed: int = 0
    bars_written: int = 0
    backfilled: list[str] = []
    errors: dict[str, str] = {}


def start_date_for(last: date | None, today: date, backfill_years: int) -> date:
    if last is None:
        return today - timedelta(days=365 * backfill_years + 1)
    return last - timedelta(days=OVERLAP_DAYS)


async def ingest_prices(
    provider: MarketDataProvider,
    repo: MarketRepository,
    symbols: Sequence[str],
    today: date,
    backfill_years: int = 2,
    concurrency: int = 4,
) -> PriceIngestStats:
    stats = PriceIngestStats(symbols=len(symbols))
    sem = asyncio.Semaphore(concurrency)

    async def one(symbol: str) -> None:
        async with sem:
            last = await repo.max_ohlcv_date(symbol)
            start = start_date_for(last, today, backfill_years)
            try:
                series = await provider.get_ohlcv(symbol, start=start, end=today)
            except ProviderError as exc:
                stats.failed += 1
                stats.errors[symbol] = str(exc)
                logger.warning("price fetch failed", extra={"symbol": symbol, "error": str(exc)})
                return
            stats.bars_written += await repo.upsert_ohlcv(symbol, series.bars, series.source)
            stats.ok += 1
            if last is None:
                stats.backfilled.append(symbol)

    await asyncio.gather(*(one(s) for s in symbols))
    stats.backfilled.sort()
    logger.info("prices ingested", extra=stats.model_dump(exclude={"errors"}))
    return stats
