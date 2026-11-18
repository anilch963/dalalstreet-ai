from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from app.api.routes.health import get_health_checks
from app.config import Settings
from app.main import create_app


async def _ok(_: Request) -> None:
    return None


async def _fail(_: Request) -> None:
    raise ConnectionError("unreachable")


@pytest.fixture(autouse=True)
def _no_real_secrets(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Unit tests must never reach OpenAI: replace any real key from .env with a dummy."""
    from app.config import get_settings

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")
    monkeypatch.setenv("CHECKPOINTER", "memory")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def mcp_deps() -> Iterator[Any]:
    """MCP dependency container, reset after each test so fakes never leak."""
    from mcp_servers.common import deps

    deps.reset()
    yield deps
    deps.reset()


@pytest.fixture
def settings() -> Settings:
    # Point at unroutable services: nothing in unit tests may touch the network.
    return Settings(
        environment="test",
        database_url="postgresql+asyncpg://test:test@127.0.0.1:1/test",
        redis_url="redis://127.0.0.1:1/0",
        openai_api_key=None,
        health_check_timeout_s=0.2,
        checkpointer="memory",
    )


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings)
    app.dependency_overrides[get_health_checks] = lambda: {"database": _ok, "redis": _ok}
    with TestClient(app) as c:
        yield c


@pytest.fixture
def degraded_client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings)
    app.dependency_overrides[get_health_checks] = lambda: {"database": _ok, "redis": _fail}
    with TestClient(app) as c:
        yield c
