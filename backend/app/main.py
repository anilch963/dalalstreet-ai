"""FastAPI application factory."""

import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.agents.base import AgentDeps
from app.alerts.bus import RedisAlertBus
from app.api.routes import alerts, analyze, auth, filings, health, market, stocks, watchlist
from app.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.metrics import MetricsMiddleware
from app.db.session import create_engine, create_sessionmaker
from app.graph.builder import build_graph
from app.graph.checkpointer import open_checkpointer
from app.llm import openai_llm
from app.observability import configure_azure_monitor, configure_tracing
from app.repositories.users import SqlUserStore
from app.services.digest_cache import DigestCache
from app.services.mcp_client import get_mcp_client
from app.services.ratelimit import RateLimiter
from app.services.redis_client import RedisService
from app.services.toolbox import McpToolbox

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    async with AsyncExitStack() as stack:
        app.state.engine = create_engine(settings.database_url)
        app.state.sessionmaker = create_sessionmaker(app.state.engine)
        app.state.redis = RedisService(settings.redis_url)
        app.state.user_store = SqlUserStore(app.state.sessionmaker)
        app.state.rate_limiter = RateLimiter(app.state.redis.client)
        app.state.alert_bus = RedisAlertBus(
            app.state.redis.client, settings.alerts_stream, settings.alerts_stream_maxlen
        )
        app.state.digest_cache = DigestCache(app.state.redis.client, settings.digest_ttl_s)
        # MCP client / toolbox connect lazily on first tool call.
        app.state.toolbox = McpToolbox(get_mcp_client(), settings.mcp_servers)
        app.state.agent_deps = AgentDeps(
            toolbox=app.state.toolbox, llm=openai_llm, agent_timeout_s=settings.agent_timeout_s
        )
        checkpointer = await open_checkpointer(settings, stack)
        app.state.graph = build_graph(app.state.agent_deps, checkpointer)
        logger.info("startup complete", extra={"environment": settings.environment})
        try:
            yield
        finally:
            await app.state.toolbox.aclose()
            await app.state.redis.close()
            await app.state.engine.dispose()
            logger.info("shutdown complete")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    configure_tracing(settings)
    configure_azure_monitor(settings)

    app = FastAPI(title=settings.app_name, version=settings.version, lifespan=lifespan)
    app.state.settings = settings

    app.add_middleware(MetricsMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(SQLAlchemyError)
    async def database_unavailable(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        # Login, watchlists and alerts need Postgres; say so instead of a bare 500.
        logger.error("database error", extra={"path": request.url.path, "error": repr(exc)})
        return JSONResponse(
            status_code=503,
            content={
                "detail": "Database unavailable - accounts, watchlists and alerts need "
                "Postgres (run migrations: alembic upgrade head)."
            },
        )

    app.include_router(health.router)
    app.include_router(analyze.router)
    app.include_router(stocks.router)
    app.include_router(market.router)
    app.include_router(filings.router)
    app.include_router(auth.router)
    app.include_router(watchlist.router)
    app.include_router(alerts.router)
    app.include_router(alerts.ws_router)
    return app


app = create_app()
