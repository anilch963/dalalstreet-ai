"""Eval harness: live LLM + live market data, gated by thresholds.yaml.

Run from backend/:   uv run pytest ../evals -v
Without OPENAI_API_KEY the LLM-backed suites are skipped.
"""

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

EVALS = Path(__file__).resolve().parent
BACKEND = EVALS.parent / "backend"
sys.path.insert(0, str(BACKEND))

os.environ.setdefault("CHECKPOINTER", "memory")
os.environ.setdefault("FILINGS_STORE", "local")

from app.config import get_settings  # noqa: E402

THRESHOLDS: dict[str, float] = yaml.safe_load((EVALS / "thresholds.yaml").read_text())
RESULTS: dict[str, dict[str, Any]] = {}

requires_openai = pytest.mark.skipif(
    get_settings().openai_api_key is None, reason="OPENAI_API_KEY not set"
)


def record(suite: str, metrics: dict[str, Any], details: Any = None) -> list[str]:
    """Store metrics for the summary; return threshold failures."""
    RESULTS[suite] = {"metrics": metrics, "details": details}
    return [
        f"{k}={metrics[k]:.3f} < {THRESHOLDS[k]}"
        for k in metrics
        if k in THRESHOLDS and isinstance(metrics[k], int | float) and metrics[k] < THRESHOLDS[k]
    ]


# --- dev-environment stand-ins: fail fast instead of slow TCP timeouts --------------------


class NoDbRepo:
    """Symbols from the bundled NIFTY 50 list; everything else behaves like a DB outage."""

    def __init__(self) -> None:
        from app.repositories.market import SymbolInfo
        from app.scripts.seed_symbols import load_local_constituents

        self.symbols = [
            SymbolInfo(**c.model_dump(), index_membership=["NIFTY 50"])
            for c in load_local_constituents()
        ]

    async def list_symbols(self, index: str | None = None) -> list[Any]:
        return [s for s in self.symbols if index is None or index in s.index_membership]

    def __getattr__(self, name: str) -> Any:
        async def unavailable(*a: Any, **k: Any) -> Any:
            raise OSError("database not configured for evals")

        return unavailable


class NoRedis:
    async def get(self, name: str) -> Any:
        raise ConnectionError("redis not configured for evals")

    async def set(self, name: str, value: Any, ex: int | None = None) -> Any:
        raise ConnectionError("redis not configured for evals")


@pytest.fixture(scope="session")
def live_mcp_deps() -> Any:
    from app.services.cache import RedisCache
    from mcp_servers.common import deps

    if not os.environ.get("EVAL_USE_DB"):
        deps.override(repo=NoDbRepo())
    if not os.environ.get("EVAL_USE_REDIS"):
        deps.override(cache=RedisCache(NoRedis(), cooldown_s=3600))
    # Production warms the reranker at filings-server start-up; do the same before timing.
    from app.rag.rerank import load_reranker

    deps.override(reranker=load_reranker(get_settings().reranker_model))
    return deps


def pytest_terminal_summary(terminalreporter: Any) -> None:
    if not RESULTS:
        return
    out_dir = EVALS / "results"
    out_dir.mkdir(exist_ok=True)
    payload = {"generated_at": datetime.now(UTC).isoformat(), "thresholds": THRESHOLDS,
               "suites": RESULTS}
    (out_dir / "latest.json").write_text(json.dumps(payload, indent=2, default=str))
    tr = terminalreporter
    tr.section("Eval summary")
    tr.write_line(f"{'suite':<10} {'metric':<32} {'value':>10} {'threshold':>10}  status")
    tr.write_line("-" * 74)
    for suite, data in RESULTS.items():
        for k, v in data["metrics"].items():
            thr = THRESHOLDS.get(k)
            if isinstance(v, float):
                val = f"{v:.3f}"
            else:
                val = str(v)
            status = "" if thr is None else ("PASS" if v >= thr else "FAIL")
            tr.write_line(f"{suite:<10} {k:<32} {val:>10} {'' if thr is None else thr:>10}  {status}")
    tr.write_line(f"\nfull results: {out_dir / 'latest.json'}")
