"""Application settings loaded from environment / .env via pydantic-settings."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # backend/.env first, then repo-root .env (used by docker compose).
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "DalalStreet AI"
    version: str = "0.1.0"
    environment: Literal["dev", "test", "staging", "prod"] = "dev"
    log_level: str = "INFO"
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = ["http://localhost:5173"]

    database_url: str = "postgresql+asyncpg://dalal:dalal@localhost:5432/dalalstreet"
    redis_url: str = "redis://localhost:6379/0"

    openai_api_key: SecretStr | None = None
    openai_reasoning_model: str = "gpt-4o"
    openai_specialist_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-large"

    market_timezone: str = "Asia/Kolkata"
    health_check_timeout_s: float = 1.5

    # --- Market data / ingestion ---
    market_data_provider: Literal["yfinance"] = "yfinance"
    price_backfill_years: int = 2
    http_timeout_s: float = 20.0
    # Honest feed-reader identity for RSS / news requests (some feeds 403 python-httpx).
    http_user_agent: str = "DalalStreetAI/0.1 (RSS reader; educational research)"
    # Honest, identifying User-Agent. One request per scheduled run, retries with backoff.
    # NSE may refuse automated clients; the job then fails gracefully and data can be
    # loaded with `python -m app.scripts.ingest fii-dii --csv <NSE report export>`.
    nse_user_agent: str = "DalalStreetAI/0.1 (educational research; daily FII/DII summary)"
    news_feeds: dict[str, str] = {
        "et_markets": "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
        "moneycontrol": "https://www.moneycontrol.com/rss/marketreports.xml",
        "business_standard": "https://www.business-standard.com/rss/markets-106.rss",
    }

    # --- Cache TTLs ---
    quote_ttl_market_s: int = 15
    quote_ttl_closed_s: int = 12 * 3600
    global_ttl_s: int = 60
    global_news_ttl_s: int = 600

    # --- Agents / graph ---
    agent_timeout_s: float = 20.0
    checkpointer: Literal["redis", "memory"] = "redis"
    checkpoint_ttl_minutes: int = 7 * 24 * 60

    # --- Auth / limits (Phase 6) ---
    jwt_secret: SecretStr | None = None  # REQUIRED in staging/prod; dev uses a per-process key
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 7 * 24 * 60
    rate_limit_analysis_per_min: int = 10
    rate_limit_default_per_min: int = 120
    rate_limit_auth_per_min: int = 10

    # --- Alerts & digests ---
    alerts_stream: str = "alerts:hits"
    alerts_stream_maxlen: int = 10_000
    digest_ttl_s: int = 36 * 3600
    ws_heartbeat_ms: int = 15000

    # --- Risk scorer (weights are renormalised over available components) ---
    risk_weights: dict[str, float] = {
        "technical": 0.20,
        "fundamental": 0.15,
        "flows": 0.10,
        "sentiment": 0.10,
        "event": 0.15,
        "volatility": 0.15,
        "beta": 0.15,
    }

    # --- Guardrail ---
    guardrail_tolerance_pct: float = 0.5
    guardrail_max_retries: int = 2

    # --- Observability ---
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_project: str = "dalalstreet-ai"
    # Azure: set by Container Apps; used only when the `azure` extra is installed.
    applicationinsights_connection_string: SecretStr | None = None
    # ARQ crons the worker schedules (function names). None = all. On Azure the ingestion
    # crons run as Container Apps Jobs instead, so the worker only keeps the alert monitor.
    worker_cron_jobs: list[str] | None = None
    # USD per 1M tokens (input, output). Estimates — update when OpenAI pricing changes.
    llm_prices_usd_per_mtok: dict[str, tuple[float, float]] = {
        "gpt-4o": (2.50, 10.00),
        "gpt-4o-mini": (0.15, 0.60),
        "text-embedding-3-large": (0.13, 0.0),
        "text-embedding-3-small": (0.02, 0.0),
    }

    # --- Filings RAG ---
    filings_dir: str = str(Path(__file__).resolve().parents[2] / "data" / "filings")
    filings_store: Literal["postgres", "local"] = "postgres"
    embedding_dimensions: int = 1536  # text-embedding-3-large shortened; HNSW limit is 2000
    chunk_tokens: int = 800
    chunk_overlap_tokens: int = 100
    rag_candidates: int = 30
    rag_top_k: int = 8
    reranker_model: str = "BAAI/bge-reranker-base"
    rerank_enabled: bool = True  # set false on low-memory machines (PyTorch needs ~1.5 GB)
    rerank_pool: int = 8
    rerank_timeout_s: float = 6.0
    semantic_cache_ttl_s: int = 24 * 3600
    semantic_cache_distance: float = 0.1
    semantic_cache_embedding_model: str = "text-embedding-3-small"

    # --- MCP servers (SSE) ---
    mcp_host: str = "127.0.0.1"
    mcp_servers: dict[str, str] = {
        "market_data": "http://localhost:8101/sse",
        "technicals": "http://localhost:8102/sse",
        "flows": "http://localhost:8103/sse",
        "news": "http://localhost:8104/sse",
        "fundamentals": "http://localhost:8105/sse",
        "filings": "http://localhost:8106/sse",
        "alerts": "http://localhost:8107/sse",
    }


@lru_cache
def get_settings() -> Settings:
    return Settings()
