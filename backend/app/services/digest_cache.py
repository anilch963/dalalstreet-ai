"""Daily digests cached in Redis: digest:{SYMBOL} -> latest Digest JSON (TTL ~36h)."""

from typing import Any

from app.schemas.digest import Digest


class DigestCache:
    def __init__(self, client: Any, ttl_s: int) -> None:
        self.client = client
        self.ttl_s = ttl_s

    async def put(self, digest: Digest) -> None:
        await self.client.set(f"digest:{digest.symbol}", digest.model_dump_json(), ex=self.ttl_s)

    async def get(self, symbol: str) -> Digest | None:
        try:
            raw = await self.client.get(f"digest:{symbol}")
        except Exception:  # noqa: BLE001 - digests are optional; Redis down -> none
            return None
        return Digest.model_validate_json(raw) if raw else None
