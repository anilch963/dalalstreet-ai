"""Shared plumbing for all FastMCP servers: dependency container + server factory."""

import functools
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP
from redis.asyncio import Redis
from sqlalchemy.exc import SQLAlchemyError

from app.config import get_settings
from app.core.logging import configure_logging
from app.db.session import create_engine, create_sessionmaker
from app.providers import build_provider
from app.providers.base import MarketDataProvider
from app.providers.cached import CachedMarketDataProvider
from app.providers.fundamentals import FundamentalsProvider, YFinanceFundamentals
from app.providers.fundamentals_cached import CachedFundamentals
from app.repositories.market import MarketRepository, SqlMarketRepository
from app.services.cache import RedisCache

PORTS: dict[str, int] = {
    "market_data": 8101,
    "technicals": 8102,
    "flows": 8103,
    "news": 8104,
    "fundamentals": 8105,
    "filings": 8106,
    "alerts": 8107,
}

NO_INVENTED_NUMBERS = (
    "All numbers returned by these tools come from the underlying data source. "
    "Quote them as-is; never estimate or invent values that are not in a tool result."
)


class Deps:
    """Lazily-built shared services. Tests call `override(...)` with fakes."""

    def __init__(self) -> None:
        self._provider: MarketDataProvider | None = None
        self._repo: MarketRepository | None = None
        self._cache: RedisCache | None = None
        self._http: httpx.AsyncClient | None = None
        self._fundamentals: FundamentalsProvider | None = None
        self._filings_store: Any = None
        self._embedder: Any = None
        self._reranker: Any = None
        self._reranker_loaded = False
        self._answer_cache: Any = None
        self._user_store: Any = None

    def cache(self) -> RedisCache:
        if self._cache is None:
            client = Redis.from_url(
                get_settings().redis_url,
                decode_responses=True,
                socket_connect_timeout=1,  # fail open fast when Redis is down
                socket_timeout=2,
            )
            self._cache = RedisCache(client)
        return self._cache

    def provider(self) -> MarketDataProvider:
        if self._provider is None:
            self._provider = CachedMarketDataProvider(build_provider(), self.cache())
        return self._provider

    def fundamentals(self) -> FundamentalsProvider:
        if self._fundamentals is None:
            self._fundamentals = CachedFundamentals(YFinanceFundamentals(), self.cache())
        return self._fundamentals

    def filings_store(self) -> Any:
        if self._filings_store is None:
            from app.rag.store import build_store

            self._filings_store = build_store()
        return self._filings_store

    def embedder(self) -> Any:
        if self._embedder is None:
            from app.rag.embeddings import build_embedder

            self._embedder = build_embedder()
        return self._embedder

    def reranker(self) -> Any:
        """Cross-encoder if loaded, else None (search falls back to RRF). Never blocks."""
        if self._reranker_loaded:
            return self._reranker
        from app.rag.rerank import start_reranker

        s = get_settings()
        if not s.rerank_enabled:
            return None
        return start_reranker(s.reranker_model).ready()

    def answer_cache(self) -> Any:
        if self._answer_cache is None:
            from app.rag.semantic_cache import build_answer_cache

            self._answer_cache = build_answer_cache()
        return self._answer_cache

    def user_store(self) -> Any:
        if self._user_store is None:
            from app.repositories.users import SqlUserStore

            engine = create_engine(get_settings().database_url)
            self._user_store = SqlUserStore(create_sessionmaker(engine))
        return self._user_store

    def repo(self) -> MarketRepository:
        if self._repo is None:
            engine = create_engine(get_settings().database_url)
            self._repo = SqlMarketRepository(create_sessionmaker(engine))
        return self._repo

    def http(self) -> httpx.AsyncClient:
        if self._http is None:
            settings = get_settings()
            self._http = httpx.AsyncClient(
                timeout=settings.http_timeout_s,
                follow_redirects=True,
                headers={"User-Agent": settings.http_user_agent},
            )
        return self._http

    def override(self, **services: Any) -> None:
        for name, value in services.items():
            if not hasattr(self, f"_{name}"):
                raise AttributeError(f"unknown dependency {name!r}")
            setattr(self, f"_{name}", value)
            if name == "reranker":
                self._reranker_loaded = True

    def reset(self) -> None:
        self.__init__()  # type: ignore[misc]


deps = Deps()


def db_tool[**P, R](fn: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
    """Turn database connectivity errors into a short, actionable tool error.

    Apply *under* @mcp.tool(); functools.wraps keeps the signature FastMCP inspects.
    """

    @functools.wraps(fn)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return await fn(*args, **kwargs)
        except (SQLAlchemyError, OSError) as exc:
            logging.getLogger(__name__).error(
                "database error in tool", extra={"tool": fn.__name__, "error": repr(exc)}
            )
            raise RuntimeError(
                "Database unavailable - is Postgres running and migrated "
                "(alembic upgrade head)? This tool needs stored data."
            ) from exc

    return wrapper


def create_server(name: str, instructions: str) -> FastMCP:
    settings = get_settings()
    return FastMCP(
        name,
        instructions=f"{instructions}\n\n{NO_INVENTED_NUMBERS}",
        host=settings.mcp_host,
        port=PORTS[name],
        log_level="INFO",
    )


def run(server: FastMCP) -> None:
    configure_logging(get_settings().log_level)
    logging.getLogger(__name__).info(
        "starting MCP server", extra={"server": server.name, "port": server.settings.port}
    )
    server.run(transport="sse")
