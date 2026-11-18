"""Daily fundamentals refresh: quarterly results + results/ex-dividend calendar."""

import asyncio
import logging
from collections.abc import Sequence

from pydantic import BaseModel

from app.providers.base import ProviderError
from app.providers.fundamentals import FundamentalsProvider
from app.repositories.market import MarketRepository

logger = logging.getLogger(__name__)


class FundamentalsIngestStats(BaseModel):
    symbols: int = 0
    ok: int = 0
    quarters_written: int = 0
    events_written: int = 0
    failed_quarterly: list[str] = []
    failed_events: list[str] = []


async def ingest_fundamentals(
    provider: FundamentalsProvider,
    repo: MarketRepository,
    symbols: Sequence[str],
    concurrency: int = 4,
) -> FundamentalsIngestStats:
    stats = FundamentalsIngestStats(symbols=len(symbols))
    sem = asyncio.Semaphore(concurrency)

    async def one(sym: str) -> None:
        async with sem:
            any_ok = False
            try:
                stats.quarters_written += await repo.upsert_quarterly(
                    await provider.get_quarterly(sym)
                )
                any_ok = True
            except ProviderError as exc:
                stats.failed_quarterly.append(sym)
                logger.info("quarterly fetch failed", extra={"symbol": sym, "error": str(exc)})
            try:
                stats.events_written += await repo.upsert_events(await provider.get_events(sym))
                any_ok = True
            except ProviderError as exc:
                stats.failed_events.append(sym)
                logger.info("calendar fetch failed", extra={"symbol": sym, "error": str(exc)})
            if any_ok:
                stats.ok += 1

    await asyncio.gather(*(one(s) for s in symbols))
    stats.failed_quarterly.sort()
    stats.failed_events.sort()
    logger.info("fundamentals ingested", extra=stats.model_dump())
    return stats
