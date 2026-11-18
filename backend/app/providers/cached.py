"""Caching wrapper around any MarketDataProvider."""

from datetime import date

from app.providers.base import (
    Exchange,
    GlobalQuote,
    Interval,
    MarketDataProvider,
    OhlcvSeries,
    Quote,
    normalize_index,
    normalize_symbol,
)
from app.services.cache import RedisCache, cached, global_ttl, ohlcv_ttl, quote_ttl


class CachedMarketDataProvider:
    def __init__(self, inner: MarketDataProvider, cache: RedisCache) -> None:
        self.inner = inner
        self.cache = cache
        self.name = f"{inner.name}+cache"

    async def get_quote(self, symbol: str, exchange: Exchange = "NSE") -> Quote:
        return await self._quote(normalize_symbol(symbol), exchange)

    @cached("quote", ttl=quote_ttl)
    async def _quote(self, symbol: str, exchange: Exchange) -> Quote:
        return await self.inner.get_quote(symbol, exchange)

    async def get_ohlcv(
        self,
        symbol: str,
        start: date,
        end: date | None = None,
        interval: Interval = "1d",
        exchange: Exchange = "NSE",
    ) -> OhlcvSeries:
        return await self._ohlcv(normalize_symbol(symbol), start, end, interval, exchange)

    @cached("ohlcv", ttl=ohlcv_ttl)
    async def _ohlcv(
        self, symbol: str, start: date, end: date | None, interval: Interval, exchange: Exchange
    ) -> OhlcvSeries:
        return await self.inner.get_ohlcv(symbol, start, end, interval, exchange)

    async def get_index(self, index: str) -> Quote:
        return await self._index(normalize_index(index))

    @cached("index", ttl=quote_ttl)
    async def _index(self, code: str) -> Quote:
        return await self.inner.get_index(code)

    @cached("global", ttl=global_ttl)
    async def get_global(self) -> list[GlobalQuote]:
        return await self.inner.get_global()
