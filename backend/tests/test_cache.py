from datetime import UTC, date, datetime

from app.core.market_calendar import IST, next_eod
from app.providers.cached import CachedMarketDataProvider
from app.services.cache import RedisCache, ohlcv_ttl, quote_ttl
from tests.fakes import BrokenRedis, FakeProvider, FakeRedis, make_bars


def test_quote_ttl_short_in_market_hours_long_after_close() -> None:
    assert quote_ttl(datetime(2026, 11, 18, 10, 0, tzinfo=IST)) == 15
    assert quote_ttl(datetime(2026, 11, 18, 17, 0, tzinfo=IST)) == 12 * 3600
    assert quote_ttl(datetime(2026, 11, 21, 11, 0, tzinfo=IST)) == 12 * 3600  # Saturday


def test_next_eod_rolls_over_weekends_and_holidays() -> None:
    # Wed before 16:00 -> same day
    assert next_eod(datetime(2026, 11, 18, 12, 0, tzinfo=IST)) == datetime(
        2026, 11, 18, 16, 0, tzinfo=IST
    )
    # Fri after 16:00 -> Mon
    assert next_eod(datetime(2026, 11, 20, 16, 5, tzinfo=IST)).date() == date(2026, 11, 23)
    # Mon 23 Nov 2026 after EOD -> Tue 24 Nov is Guru Nanak Jayanti -> Wed 25
    assert next_eod(datetime(2026, 11, 23, 18, 0, tzinfo=IST)).date() == date(2026, 11, 25)


def test_ohlcv_ttl_lasts_until_next_eod() -> None:
    now = datetime(2026, 11, 18, 15, 0, tzinfo=IST)
    assert ohlcv_ttl(now) == 3600
    assert ohlcv_ttl(datetime(2026, 11, 18, 10, 0, tzinfo=UTC)) == 30 * 60  # 15:30 IST


async def test_cached_provider_hits_cache_on_second_call() -> None:
    inner = FakeProvider({"RELIANCE": make_bars(30)})
    redis = FakeRedis()
    p = CachedMarketDataProvider(inner, RedisCache(redis))

    q1 = await p.get_quote("reliance.ns")
    q2 = await p.get_quote("RELIANCE")
    assert q1 == q2
    assert [c[0] for c in inner.calls] == ["get_quote"]  # second call served from cache
    key = next(iter(redis.store))
    assert key.startswith("cache:quote:RELIANCE") and redis.ttls[key] in (15, 12 * 3600)

    s1 = await p.get_ohlcv("RELIANCE", start=date(2024, 1, 1))
    s2 = await p.get_ohlcv("RELIANCE", start=date(2024, 1, 1))
    assert s1 == s2 and len(s1.bars) == 30
    assert sum(1 for c in inner.calls if c[0] == "get_ohlcv") == 1

    g = await p.get_global()
    assert (await p.get_global()) == g
    assert sum(1 for c in inner.calls if c[0] == "get_global") == 1


async def test_circuit_breaker_skips_redis_after_failure() -> None:
    class CountingBroken(BrokenRedis):
        calls = 0

        async def get(self, name: str) -> None:  # type: ignore[override]
            CountingBroken.calls += 1
            raise ConnectionError("down")

    cache = RedisCache(CountingBroken(), cooldown_s=60)
    assert await cache.get("a") is None
    assert await cache.get("b") is None
    await cache.set("c", "v", 10)
    assert CountingBroken.calls == 1 and not cache.available
    cache._down_until = 0  # cooldown elapsed
    assert cache.available


async def test_cache_fails_open_when_redis_is_down() -> None:
    inner = FakeProvider({"TCS": make_bars(5)})
    p = CachedMarketDataProvider(inner, RedisCache(BrokenRedis()))
    assert (await p.get_quote("TCS")).symbol == "TCS"
    assert (await p.get_quote("TCS")).symbol == "TCS"
    assert len(inner.calls) == 1  # Redis down: no crash, and the in-process L1 still caches


async def test_l1_respects_ttl_and_size() -> None:
    cache = RedisCache(BrokenRedis(), l1_size=2)
    await cache.set("a", "1", 60)
    await cache.set("b", "2", 60)
    await cache.set("c", "3", 60)
    assert await cache.get("a") is None and await cache.get("c") == "3"  # LRU evicted "a"
    cache._l1["c"] = (0.0, "3")  # expired
    assert await cache.get("c") is None


async def test_single_flight_coalesces_concurrent_misses() -> None:
    import asyncio

    class SlowProvider(FakeProvider):
        async def get_quote(self, symbol, exchange="NSE"):  # type: ignore[no-untyped-def]
            await asyncio.sleep(0.05)
            return await super().get_quote(symbol, exchange)

    inner = SlowProvider({"TCS": make_bars(5)})
    p = CachedMarketDataProvider(inner, RedisCache(FakeRedis()))
    quotes = await asyncio.gather(*(p.get_quote("TCS") for _ in range(10)))
    assert len({q.price for q in quotes}) == 1
    assert len(inner.calls) == 1  # one upstream call for 10 concurrent requests
    assert p.cache.inflight == {}
