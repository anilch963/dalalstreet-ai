"""Alert hit transport: Redis Streams in production, in-memory for tests/dev.

`listen()` yields AlertHit for one user, or None as a heartbeat when nothing arrived
within `block_ms` (the WebSocket turns that into a ping)."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any, Protocol

from app.schemas.alert import AlertHit

logger = logging.getLogger(__name__)


class AlertBus(Protocol):
    async def publish(self, hit: AlertHit) -> None: ...

    def listen(self, user_id: str, block_ms: int = 15000) -> AsyncIterator[AlertHit | None]: ...


class RedisAlertBus:
    def __init__(self, client: Any, stream: str, maxlen: int = 10_000) -> None:
        self.client = client
        self.stream = stream
        self.maxlen = maxlen

    async def publish(self, hit: AlertHit) -> None:
        await self.client.xadd(
            self.stream, {"data": hit.model_dump_json()}, maxlen=self.maxlen, approximate=True
        )

    async def listen(self, user_id: str, block_ms: int = 15000) -> AsyncIterator[AlertHit | None]:
        last_id = "$"  # only hits that arrive after the client connects
        while True:
            resp = await self.client.xread({self.stream: last_id}, block=block_ms, count=50)
            if not resp:
                yield None
                continue
            for _stream, entries in resp:
                for entry_id, fields in entries:
                    last_id = entry_id
                    raw = fields.get("data") or fields.get(b"data")
                    try:
                        hit = AlertHit.model_validate_json(raw)
                    except (ValueError, TypeError):
                        logger.warning("bad alert entry", extra={"id": str(entry_id)})
                        continue
                    if hit.user_id == user_id:
                        yield hit


class InMemoryAlertBus:
    def __init__(self) -> None:
        self.published: list[AlertHit] = []
        self._queues: list[tuple[str, asyncio.Queue[AlertHit]]] = []

    async def publish(self, hit: AlertHit) -> None:
        self.published.append(hit)
        for uid, q in self._queues:
            if uid == hit.user_id:
                q.put_nowait(hit)

    async def listen(self, user_id: str, block_ms: int = 15000) -> AsyncIterator[AlertHit | None]:
        q: asyncio.Queue[AlertHit] = asyncio.Queue()
        self._queues.append((user_id, q))
        try:
            while True:
                try:
                    yield await asyncio.wait_for(q.get(), timeout=block_ms / 1000)
                except TimeoutError:
                    yield None
        finally:
            self._queues.remove((user_id, q))


class AlertStateStore(Protocol):
    async def get(self, alert_id: int) -> dict[str, Any]: ...

    async def set(self, alert_id: int, state: dict[str, Any]) -> None: ...


class RedisAlertState:
    KEY = "alerts:state"

    def __init__(self, client: Any) -> None:
        self.client = client

    async def get(self, alert_id: int) -> dict[str, Any]:
        raw = await self.client.hget(self.KEY, str(alert_id))
        return json.loads(raw) if raw else {}

    async def set(self, alert_id: int, state: dict[str, Any]) -> None:
        await self.client.hset(self.KEY, str(alert_id), json.dumps(state, default=str))


class InMemoryAlertState:
    def __init__(self) -> None:
        self.data: dict[int, dict[str, Any]] = {}

    async def get(self, alert_id: int) -> dict[str, Any]:
        return dict(self.data.get(alert_id, {}))

    async def set(self, alert_id: int, state: dict[str, Any]) -> None:
        self.data[alert_id] = state
