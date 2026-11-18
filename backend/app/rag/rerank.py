"""Cross-encoder reranking (bge-reranker-base via sentence-transformers).

sentence-transformers pulls in PyTorch (~1 GB), so it is an optional extra:
    uv sync --extra rerank
Without it, `load_reranker()` returns None and retrieval keeps the RRF order.
"""

import asyncio
import logging
from collections.abc import Sequence
from functools import lru_cache
from typing import Any, Protocol

logger = logging.getLogger(__name__)


class Reranker(Protocol):
    async def score(self, query: str, passages: Sequence[str]) -> list[float]: ...


class CrossEncoderReranker:
    def __init__(self, model: Any) -> None:
        self.model = model

    async def score(self, query: str, passages: Sequence[str]) -> list[float]:
        pairs = [(query, p[:2000]) for p in passages]
        scores = await asyncio.to_thread(self.model.predict, pairs)
        return [float(s) for s in scores]


@lru_cache
def load_reranker(model_name: str) -> CrossEncoderReranker | None:
    try:
        from sentence_transformers import CrossEncoder
    except ImportError:
        logger.info("sentence-transformers not installed; reranking disabled (RRF order kept)")
        return None
    try:
        return CrossEncoderReranker(CrossEncoder(model_name, max_length=512))
    except Exception as exc:  # noqa: BLE001 - model download/load failure must not break RAG
        logger.warning("reranker unavailable", extra={"model": model_name, "error": repr(exc)})
        return None
