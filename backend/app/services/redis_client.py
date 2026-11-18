"""Async Redis client wrapper (redis-py asyncio)."""

from fastapi import Request
from redis.asyncio import Redis


class RedisService:
    def __init__(self, url: str) -> None:
        # from_url does not connect; the pool connects on first command.
        self.client: Redis = Redis.from_url(
            url, decode_responses=True, socket_connect_timeout=1, socket_timeout=5
        )

    async def ping(self) -> bool:
        return bool(await self.client.ping())

    async def close(self) -> None:
        await self.client.aclose()


def get_redis(request: Request) -> RedisService:
    service: RedisService = request.app.state.redis
    return service
