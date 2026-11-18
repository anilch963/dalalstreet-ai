"""Redis-backed caching for async methods, with market-aware TTL policies."""

import functools
import logging
import typing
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
    """Fail-open cache: Redis problems are logged and treated as a miss."""

    def __init__(self, client: AsyncKV, namespace: str = "cache") -> None:
        self.client = client
        self.namespace = namespace

    def key(self, *parts: object) -> str:
        return ":".join([self.namespace, *(str(p) for p in parts)])

    async def get(self, key: str) -> str | None:
        try:
            value = await self.client.get(key)
        except Exception as exc:  # noqa: BLE001
            logger.warning("cache get failed", extra={"key": key, "error": repr(exc)})
            return None
        if isinstance(value, bytes):
            return value.decode()
        return value  # type: ignore[no-any-return]

    async def set(self, key: str, value: str, ttl_s: int) -> None:
        try:
            await self.client.set(key, value, ex=max(1, int(ttl_s)))
        except Exception as exc:  # noqa: BLE001
            logger.warning("cache set failed", extra={"key": key, "error": repr(exc)})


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
            result = await fn(self, *args, **kwargs)
            await self.cache.set(key, adapter.dump_json(result).decode(), ttl())
            return result

        return wrapper

    return decorator
