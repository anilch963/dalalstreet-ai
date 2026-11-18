"""Caching wrapper for FundamentalsProvider (fundamentals change at most daily)."""

from app.providers.base import normalize_symbol
from app.providers.fundamentals import (
    CalendarEvent,
    FundamentalsProvider,
    QuarterlyResults,
    Ratios,
    Shareholding,
)
from app.services.cache import RedisCache, cached

TTL_S = 12 * 3600


def _ttl() -> int:
    return TTL_S


class CachedFundamentals:
    def __init__(self, inner: FundamentalsProvider, cache: RedisCache) -> None:
        self.inner = inner
        self.cache = cache
        self.name = f"{inner.name}+cache"

    async def get_ratios(self, symbol: str) -> Ratios:
        return await self._ratios(normalize_symbol(symbol))

    @cached("fund:ratios", ttl=_ttl)
    async def _ratios(self, symbol: str) -> Ratios:
        return await self.inner.get_ratios(symbol)

    async def get_quarterly(self, symbol: str) -> QuarterlyResults:
        return await self._quarterly(normalize_symbol(symbol))

    @cached("fund:quarterly", ttl=_ttl)
    async def _quarterly(self, symbol: str) -> QuarterlyResults:
        return await self.inner.get_quarterly(symbol)

    async def get_shareholding(self, symbol: str) -> Shareholding:
        return await self._holders(normalize_symbol(symbol))

    @cached("fund:holders", ttl=_ttl)
    async def _holders(self, symbol: str) -> Shareholding:
        return await self.inner.get_shareholding(symbol)

    async def get_events(self, symbol: str) -> list[CalendarEvent]:
        return await self._events(normalize_symbol(symbol))

    @cached("fund:events", ttl=_ttl)
    async def _events(self, symbol: str) -> list[CalendarEvent]:
        return await self.inner.get_events(symbol)
