"""Cross-encoder reranking (bge-reranker-base via sentence-transformers).

sentence-transformers pulls in PyTorch (~1 GB), so it is an optional extra:
    uv sync --extra rerank

Loading the model can take minutes on a cold CPU box, so it NEVER happens on a request:
`BackgroundReranker` starts loading in a thread at server start-up and, until it is ready
(or if the extra is missing), searches simply keep the RRF order.
"""

import asyncio
import logging
import threading
from collections.abc import Sequence
from typing import Any, Protocol

logger = logging.getLogger(__name__)

PASSAGE_CHARS = 1000  # ~250 tokens; keeps CPU scoring of an 8-passage pool to a few seconds
MAX_LENGTH = 384


class Reranker(Protocol):
    async def score(self, query: str, passages: Sequence[str]) -> list[float]: ...


class CrossEncoderReranker:
    def __init__(self, model: Any) -> None:
        self.model = model

    async def score(self, query: str, passages: Sequence[str]) -> list[float]:
        pairs = [(query, p[:PASSAGE_CHARS]) for p in passages]
        scores = await asyncio.to_thread(self.model.predict, pairs)
        return [float(s) for s in scores]


def _load(model_name: str) -> CrossEncoderReranker | None:
    try:
        from sentence_transformers import CrossEncoder
    except ImportError:
        logger.info("sentence-transformers not installed; reranking disabled (RRF order kept)")
        return None
    try:
        return CrossEncoderReranker(CrossEncoder(model_name, max_length=MAX_LENGTH))
    except Exception as exc:  # noqa: BLE001 - model download/load failure must not break RAG
        logger.warning("reranker unavailable", extra={"model": model_name, "error": repr(exc)})
        return None


class BackgroundReranker:
    """Loads the cross-encoder in a daemon thread; `ready()` never blocks."""

    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self._model: CrossEncoderReranker | None = None
        self._done = threading.Event()
        threading.Thread(target=self._run, name="reranker-loader", daemon=True).start()

    def _run(self) -> None:
        self._model = _load(self.model_name)
        self._done.set()
        if self._model:
            logger.info("reranker ready", extra={"model": self.model_name})

    def ready(self) -> CrossEncoderReranker | None:
        return self._model if self._done.is_set() else None

    def wait(self, timeout: float | None = None) -> CrossEncoderReranker | None:
        self._done.wait(timeout)
        return self._model


_holders: dict[str, BackgroundReranker] = {}


def start_reranker(model_name: str) -> BackgroundReranker:
    if model_name not in _holders:
        _holders[model_name] = BackgroundReranker(model_name)
    return _holders[model_name]


def load_reranker(model_name: str, timeout: float | None = None) -> CrossEncoderReranker | None:
    """Blocking load (scripts/evals): start or join the background load and wait."""
    return start_reranker(model_name).wait(timeout)
