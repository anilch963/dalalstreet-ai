"""Checkpointer selection: Redis Stack (AsyncRedisSaver) with in-memory fallback."""

import logging
from contextlib import AsyncExitStack
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver

from app.config import Settings

logger = logging.getLogger(__name__)


async def open_checkpointer(settings: Settings, stack: AsyncExitStack) -> BaseCheckpointSaver[Any]:
    if settings.checkpointer == "redis":
        try:
            from langgraph.checkpoint.redis.aio import AsyncRedisSaver

            saver = await stack.enter_async_context(
                AsyncRedisSaver.from_conn_string(
                    settings.redis_url, ttl={"default_ttl": settings.checkpoint_ttl_minutes}
                )
            )
            await saver.asetup()
            logger.info("using Redis checkpointer")
            return saver
        except Exception as exc:  # noqa: BLE001 - dev without Redis Stack still works
            logger.warning(
                "Redis checkpointer unavailable; falling back to in-memory",
                extra={"error": repr(exc)},
            )
    return InMemorySaver()
