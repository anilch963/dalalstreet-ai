"""RedisVL SemanticCache for RAG answers (24h TTL), scoped by symbol. Fail-open."""

import asyncio
import json
import logging
import time
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class AnswerCache(Protocol):
    async def lookup(self, question: str, symbol: str | None) -> dict[str, Any] | None: ...

    async def store(self, question: str, symbol: str | None, answer: dict[str, Any]) -> None: ...


class NullCache:
    async def lookup(self, question: str, symbol: str | None) -> dict[str, Any] | None:
        return None

    async def store(self, question: str, symbol: str | None, answer: dict[str, Any]) -> None:
        return None


class RedisVLAnswerCache:
    def __init__(
        self,
        redis_url: str,
        api_key: str,
        embedding_model: str,
        ttl_s: int,
        distance_threshold: float,
        cooldown_s: float = 300,
        call_timeout_s: float = 3.0,
    ) -> None:
        self._args = (redis_url, api_key, embedding_model, ttl_s, distance_threshold)
        self._cache: Any = None
        self._down_until = 0.0
        self.cooldown_s = cooldown_s
        self.call_timeout_s = call_timeout_s
        self._probed = False

    def _get(self) -> Any:
        if self._cache is None:
            from redisvl.extensions.cache.llm import SemanticCache
            from redisvl.utils.vectorize import OpenAITextVectorizer

            url, key, model, ttl, dist = self._args
            self._cache = SemanticCache(
                name="filings_rag_answers",
                redis_url=url,
                ttl=ttl,
                distance_threshold=dist,
                vectorizer=OpenAITextVectorizer(model=model, api_config={"api_key": key}),
                filterable_fields=[{"name": "symbol", "type": "tag"}],
            )
        return self._cache

    def _ok(self) -> bool:
        return time.monotonic() >= self._down_until

    async def _reachable(self) -> bool:
        """Cheap 1s ping before RedisVL (whose own connection retries take ~30s)."""
        if self._probed:
            return True
        from redis.asyncio import Redis

        client = Redis.from_url(self._args[0], socket_connect_timeout=1, socket_timeout=1)
        try:
            await asyncio.wait_for(client.ping(), timeout=2)
        except Exception as exc:  # noqa: BLE001
            self._trip(exc)
            return False
        finally:
            await client.aclose()
        self._probed = True
        return True

    def _trip(self, exc: Exception) -> None:
        self._down_until = time.monotonic() + self.cooldown_s
        self._cache = None
        self._probed = False
        logger.warning("semantic cache unavailable", extra={"error": repr(exc)})

    async def lookup(self, question: str, symbol: str | None) -> dict[str, Any] | None:
        if not self._ok() or not await self._reachable():
            return None
        try:
            from redisvl.query.filter import Tag

            hits = await asyncio.wait_for(
                self._get().acheck(
                    prompt=question, filter_expression=Tag("symbol") == (symbol or "_all")
                ),
                timeout=self.call_timeout_s,
            )
        except Exception as exc:  # noqa: BLE001
            self._trip(exc)
            return None
        if not hits:
            return None
        try:
            return json.loads(hits[0]["response"])  # type: ignore[no-any-return]
        except (KeyError, ValueError):
            return None

    async def store(self, question: str, symbol: str | None, answer: dict[str, Any]) -> None:
        if not self._ok() or not await self._reachable():
            return
        try:
            await asyncio.wait_for(
                self._get().astore(
                    prompt=question,
                    response=json.dumps(answer, default=str),
                    filters={"symbol": symbol or "_all"},
                ),
                timeout=self.call_timeout_s,
            )
        except Exception as exc:  # noqa: BLE001
            self._trip(exc)


def build_answer_cache() -> AnswerCache:
    from app.config import get_settings

    s = get_settings()
    if s.openai_api_key is None:
        return NullCache()
    return RedisVLAnswerCache(
        s.redis_url,
        s.openai_api_key.get_secret_value(),
        s.semantic_cache_embedding_model,
        s.semantic_cache_ttl_s,
        s.semantic_cache_distance,
    )
