import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel
from sqlalchemy import text

from app.config import get_settings
from app.core.market_calendar import is_market_open, now_ist
from app.core.metrics import REGISTRY

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])

CheckStatus = Literal["ok", "down"]


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    app: str
    version: str
    environment: str
    time_ist: str
    market_open: bool
    checks: dict[str, CheckStatus]


async def _check_database(request: Request) -> None:
    async with request.app.state.engine.connect() as conn:
        await conn.execute(text("SELECT 1"))


async def _check_redis(request: Request) -> None:
    await request.app.state.redis.ping()


CheckFn = Callable[[Request], Awaitable[None]]


def get_health_checks() -> dict[str, CheckFn]:
    """Dependency so tests can swap checks out without touching real services."""
    return {"database": _check_database, "redis": _check_redis}


async def _run(name: str, fn: CheckFn, request: Request, limit_s: float) -> CheckStatus:
    try:
        async with asyncio.timeout(limit_s):
            await fn(request)
        return "ok"
    except Exception as exc:  # noqa: BLE001 - any failure means the dependency is down
        logger.warning("health check failed", extra={"check": name, "error": repr(exc)})
        return "down"


@router.get("/health", response_model=HealthResponse)
async def health(
    request: Request, checks: dict[str, CheckFn] = Depends(get_health_checks)
) -> HealthResponse:
    """Liveness + dependency status. Always 200 while the API process is up."""
    settings = get_settings()
    names = list(checks)
    results = await asyncio.gather(
        *(_run(n, checks[n], request, settings.health_check_timeout_s) for n in names)
    )
    statuses = dict(zip(names, results, strict=True))
    return HealthResponse(
        status="ok" if all(s == "ok" for s in statuses.values()) else "degraded",
        app=settings.app_name,
        version=settings.version,
        environment=settings.environment,
        time_ist=now_ist().isoformat(timespec="seconds"),
        market_open=is_market_open(),
        checks=statuses,
    )


@router.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)
