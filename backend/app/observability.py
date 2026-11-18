"""LangSmith tracing toggle + per-request token/cost accounting."""

import logging
import os
from typing import Any

from langchain_core.callbacks import UsageMetadataCallbackHandler

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)


def configure_tracing(settings: Settings) -> bool:
    """LangChain/LangGraph read these env vars; enabling is just setting them."""
    if not settings.langsmith_tracing or settings.langsmith_api_key is None:
        os.environ.pop("LANGSMITH_TRACING", None)
        return False
    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key.get_secret_value()
    os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project
    logger.info("LangSmith tracing enabled", extra={"project": settings.langsmith_project})
    return True


def configure_azure_monitor(settings: Settings) -> bool:
    """Exports traces/logs/metrics to Application Insights when running on Azure.

    Needs the optional `azure` extra (azure-monitor-opentelemetry); a no-op otherwise.
    """
    conn = settings.applicationinsights_connection_string
    if conn is None or not conn.get_secret_value():
        return False
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor as _configure
    except ImportError:
        logger.warning("APPLICATIONINSIGHTS_CONNECTION_STRING set but `azure` extra missing")
        return False
    _configure(connection_string=conn.get_secret_value(), logger_name="app")
    logger.info("Application Insights telemetry enabled")
    return True


def _price(model: str, prices: dict[str, tuple[float, float]]) -> tuple[float, float] | None:
    # longest prefix wins: "gpt-4o-mini-2024-07-18" -> gpt-4o-mini, not gpt-4o
    for name in sorted(prices, key=len, reverse=True):
        if model.startswith(name):
            return prices[name]
    return None


def usage_summary(handler: UsageMetadataCallbackHandler) -> dict[str, Any]:
    prices = get_settings().llm_prices_usd_per_mtok
    models: dict[str, Any] = {}
    total_cost, unpriced = 0.0, []
    for model, u in handler.usage_metadata.items():
        tin, tout = int(u.get("input_tokens", 0)), int(u.get("output_tokens", 0))
        p = _price(model, prices)
        cost = (tin * p[0] + tout * p[1]) / 1e6 if p else None
        if cost is None:
            unpriced.append(model)
        else:
            total_cost += cost
        models[model] = {
            "input_tokens": tin,
            "output_tokens": tout,
            "cost_usd": round(cost, 6) if cost is not None else None,
        }
    return {
        "models": models,
        "input_tokens": sum(m["input_tokens"] for m in models.values()),
        "output_tokens": sum(m["output_tokens"] for m in models.values()),
        "cost_usd_estimate": round(total_cost, 6),
        "unpriced_models": unpriced,
        "note": "LLM calls made by the API process; embeddings inside MCP servers excluded.",
    }


class RequestUsage:
    """One per request: pass `.callbacks` to the graph, call `.finish()` at the end."""

    def __init__(self, request_kind: str, thread_id: str) -> None:
        self.handler = UsageMetadataCallbackHandler()
        self.kind = request_kind
        self.thread_id = thread_id

    @property
    def callbacks(self) -> list[Any]:
        return [self.handler]

    def finish(self) -> dict[str, Any]:
        summary = usage_summary(self.handler)
        logger.info(
            "request usage",
            extra={
                "kind": self.kind,
                "thread_id": self.thread_id,
                "input_tokens": summary["input_tokens"],
                "output_tokens": summary["output_tokens"],
                "cost_usd_estimate": summary["cost_usd_estimate"],
            },
        )
        return {"usage": summary}
