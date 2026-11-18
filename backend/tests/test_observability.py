import os

from langchain_core.callbacks import UsageMetadataCallbackHandler
from pydantic import SecretStr

from app.config import Settings
from app.observability import configure_tracing, usage_summary


def test_tracing_toggle() -> None:
    assert configure_tracing(Settings(langsmith_tracing=False)) is False
    assert "LANGSMITH_TRACING" not in os.environ
    on = Settings(langsmith_tracing=True, langsmith_api_key=SecretStr("ls-test"))
    assert configure_tracing(on) is True and os.environ["LANGSMITH_TRACING"] == "true"
    configure_tracing(Settings(langsmith_tracing=False))
    assert "LANGSMITH_TRACING" not in os.environ


def test_usage_cost_uses_longest_model_prefix() -> None:
    h = UsageMetadataCallbackHandler()
    h.usage_metadata = {  # type: ignore[assignment]
        "gpt-4o-mini-2024-07-18": {
            "input_tokens": 1_000_000,
            "output_tokens": 0,
            "total_tokens": 0,
        },
        "gpt-4o-2024-08-06": {"input_tokens": 0, "output_tokens": 100_000, "total_tokens": 0},
        "mystery-model": {"input_tokens": 10, "output_tokens": 10, "total_tokens": 0},
    }
    s = usage_summary(h)
    assert s["models"]["gpt-4o-mini-2024-07-18"]["cost_usd"] == 0.15
    assert s["models"]["gpt-4o-2024-08-06"]["cost_usd"] == 1.0
    assert s["cost_usd_estimate"] == 1.15 and s["unpriced_models"] == ["mystery-model"]
