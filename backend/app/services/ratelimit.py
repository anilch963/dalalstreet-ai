"""Per-user (or per-IP) fixed-window rate limiting in Redis. Fails open if Redis is down."""

import logging
import time
from typing import Any

logger = logging.getLogger(__name__)


class RateLimiter:
    def __init__(self, client: Any, prefix: str = "rl") -> None:
        self.client = client
        self.prefix = prefix
        self._down_until = 0.0

    async def hit(
        self, bucket: str, identity: str, limit: int, window_s: int = 60
    ) -> tuple[bool, int]:
        """Returns (allowed, retry_after_seconds)."""
        if time.monotonic() < self._down_until:
            return True, 0
        window = int(time.time() // window_s)
        key = f"{self.prefix}:{bucket}:{identity}:{window}"
        try:
            count = await self.client.incr(key)
            if count == 1:
                await self.client.expire(key, window_s + 1)
        except Exception as exc:  # noqa: BLE001 - never lock users out because Redis is down
            self._down_until = time.monotonic() + 30
            logger.warning("rate limiter unavailable; failing open", extra={"error": repr(exc)})
            return True, 0
        if count > limit:
            return False, window_s - int(time.time()) % window_s
        return True, 0
