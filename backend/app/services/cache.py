"""Redis-backed caching for async methods, with market-aware TTL policies."""

import asyncio
import functools
import logging
import time
import typing
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, ParamSpec, Protocol, TypeVar

from pydantic import TypeAdapter

from app.config import get_settings
from app.core.market_calendar import is_market_open, next_eod, now_ist

logger = logging.getLogger(__name__)

P = ParamSpec("P")
R = TypeVar("R")


class AsyncKV(Protocol):
    """The subset of redis.asyncio.Redis we use (lets tests pass a fake)."""

    async def get(self, name: str) -> Any: ...

    async def set(self, name: str, value: Any, ex: int | None = None) -> Any: ...


class RedisCache:
    """Fail-open cache: Redis problems are logged and treated as a miss.

    Circuit breaker: after a failure, Redis is skipped for `cooldown_s` so an outage
    costs one timeout, not one per call.
    L1: a small in-process TTL cache in front of Redis (same TTLs) saves round trips and
    keeps caching working while Redis is down.
    """

    def __init__(
        self,
        client: AsyncKV,
        namespace: str = "cache",
        cooldown_s: float = 30,
        l1_size: int = 512,
    ) -> None:
        self.client = client
        self.namespace = namespace
        self.cooldown_s = cooldown_s
        self._down_until = 0.0
        self.inflight: dict[str, asyncio.Future[Any]] = {}
        self._l1: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self._l1_size = l1_size

    def _l1_get(self, key: str) -> str | None:
        hit = self._l1.get(key)
        if hit is None:
            return None
        if hit[0] < time.monotonic():
            self._l1.pop(key, None)
            return None
        self._l1.move_to_end(key)
        return hit[1]

    def _l1_set(self, key: str, value: str, ttl_s: int) -> None:
        self._l1[key] = (time.monotonic() + ttl_s, value)
        self._l1.move_to_end(key)
        while len(self._l1) > self._l1_size:
            self._l1.popitem(last=False)

    def key(self, *parts: object) -> str:
        return ":".join([self.namespace, *(str(p) for p in parts)])

    @property
    def available(self) -> bool:
        return time.monotonic() >= self._down_until

    def _trip(self, op: str, key: str, exc: Exception) -> None:
        self._down_until = time.monotonic() + self.cooldown_s
        logger.warning(
            f"cache {op} failed; bypassing cache for {self.cooldown_s:.0f}s",
            extra={"key": key, "error": repr(exc)},
        )

    async def get(self, key: str) -> str | None:
        local = self._l1_get(key)
        if local is not None:
            return local
        if not self.available:
            return None
        try:
            value = await self.client.get(key)
        except Exception as exc:  # noqa: BLE001
            self._trip("get", key, exc)
            return None
        if isinstance(value, bytes):
            return value.decode()
        return value  # type: ignore[no-any-return]

    async def set(self, key: str, value: str, ttl_s: int) -> None:
        self._l1_set(key, value, max(1, int(ttl_s)))
        if not self.available:
            return
        try:
            await self.client.set(key, value, ex=max(1, int(ttl_s)))
        except Exception as exc:  # noqa: BLE001
            self._trip("set", key, exc)


# --- TTL policies -------------------------------------------------------------


def quote_ttl(now: datetime | None = None) -> int:
    """15s during market hours, 12h after close."""
    s = get_settings()
    return s.quote_ttl_market_s if is_market_open(now) else s.quote_ttl_closed_s


def ohlcv_ttl(now: datetime | None = None) -> int:
    """Until the next EOD ingestion (16:00 IST on the next trading day)."""
    now = now or now_ist()
    return max(60, int((next_eod(now) - now).total_seconds()))


def global_ttl(now: datetime | None = None) -> int:
    return get_settings().global_ttl_s


# --- decorator ----------------------------------------------------------------


class HasCache(Protocol):
    cache: RedisCache


def cached(
    prefix: str, ttl: Callable[[], int]
) -> Callable[[Callable[..., Awaitable[R]]], Callable[..., Awaitable[R]]]:
    """Cache an async *method* on `self.cache`, keyed by prefix + call arguments.

    The return value is (de)serialised with a pydantic TypeAdapter built from the
    method's return annotation, so cached and fresh results have identical types.
    """

    def decorator(fn: Callable[..., Awaitable[R]]) -> Callable[..., Awaitable[R]]:
        adapter: TypeAdapter[Any] | None = None

        @functools.wraps(fn)
        async def wrapper(self: HasCache, *args: Any, **kwargs: Any) -> R:
            nonlocal adapter
            if adapter is None:
                adapter = TypeAdapter(typing.get_type_hints(fn)["return"])
            key_parts = [*args, *(f"{k}={kwargs[k]}" for k in sorted(kwargs))]
            key = self.cache.key(prefix, *key_parts)
            hit = await self.cache.get(key)
            if hit is not None:
                return adapter.validate_json(hit)  # type: ignore[no-any-return]
            # Single-flight: concurrent misses for the same key share one upstream call
            # (several agents ask for the same symbol at the same moment on a cold cache).
            inflight = self.cache.inflight
            task = inflight.get(key)
            if task is None:

                async def fetch() -> R:
                    try:
                        result = await fn(self, *args, **kwargs)
                        await self.cache.set(key, adapter.dump_json(result).decode(), ttl())
                        return result
                    finally:
                        inflight.pop(key, None)

                task = inflight[key] = asyncio.ensure_future(fetch())
            return await asyncio.shield(task)  # type: ignore[no-any-return]

        return wrapper

    return decorator
