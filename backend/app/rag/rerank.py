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


class RerankBreaker:
    """Stops calling a reranker that keeps missing its time budget (slow CPU), so it
    costs nothing instead of adding the full budget to every search."""

    def __init__(self, max_timeouts: int = 2, cooldown_s: float = 600) -> None:
        self.max_timeouts = max_timeouts
        self.cooldown_s = cooldown_s
        self._timeouts = 0
        self._open_until = 0.0

    def available(self) -> bool:
        import time

        return time.monotonic() >= self._open_until

    def record(self, timed_out: bool) -> None:
        import time

        if not timed_out:
            self._timeouts = 0
            return
        self._timeouts += 1
        if self._timeouts >= self.max_timeouts:
            self._open_until = time.monotonic() + self.cooldown_s
            self._timeouts = 0
            logger.warning(
                "reranker repeatedly exceeded its time budget; skipping it for "
                f"{self.cooldown_s:.0f}s (use a faster CPU/GPU or raise RERANK_TIMEOUT_S)"
            )


class RerankerBusyError(RuntimeError):
    """The model is still scoring an earlier request; the caller keeps the RRF order."""


class CrossEncoderReranker:
    """One prediction at a time. A timed-out await does NOT stop the worker thread, so
    queueing more CPU-bound predictions would pile up and starve the whole server;
    instead a busy model is skipped immediately."""

    def __init__(self, model: Any) -> None:
        self.model = model
        self._busy = threading.Lock()

    async def score(self, query: str, passages: Sequence[str]) -> list[float]:
        if not self._busy.acquire(blocking=False):
            raise RerankerBusyError("reranker busy")
        pairs = [(query, p[:PASSAGE_CHARS]) for p in passages]

        def run() -> Any:
            try:
                return self.model.predict(pairs)
            finally:
                self._busy.release()

        scores = await asyncio.to_thread(run)
        return [float(s) for s in scores]


# --- process-isolated cross-encoder ------------------------------------------------------
# CPU inference holds the GIL long enough to starve an asyncio server (timeouts can't even
# fire), so production scoring runs in a 1-worker process pool with the model loaded there.

_WORKER_MODEL: Any = None


def load_cross_encoder(model_name: str) -> Any:
    """Top-level (picklable) factory, executed inside the worker process."""
    import os

    import torch
    from sentence_transformers import CrossEncoder

    torch.set_num_threads(max(1, (os.cpu_count() or 2) // 2))
    model = CrossEncoder(model_name, max_length=MAX_LENGTH)
    model.predict([("warm up", "warm up passage " * 50)] * 4)  # pay one-off init now
    return model


def _init_worker(factory: Any, arg: str) -> None:
    global _WORKER_MODEL
    _WORKER_MODEL = factory(arg)


def _predict(pairs: list[tuple[str, str]]) -> list[float]:
    return [float(x) for x in _WORKER_MODEL.predict(pairs)]


class ProcessReranker:
    """Scores in a separate process; one request at a time, busy -> skip (never queue)."""

    def __init__(self, model_name: str, factory: Any = load_cross_encoder) -> None:
        from concurrent.futures import ProcessPoolExecutor

        self.pool = ProcessPoolExecutor(
            max_workers=1, initializer=_init_worker, initargs=(factory, model_name)
        )
        self._busy = False
        self.breaker = RerankBreaker()

    def warm(self, timeout: float | None = None) -> None:
        """Blocks until the worker has loaded (and warmed) the model."""
        self.pool.submit(_predict, [("a", "b")]).result(timeout)

    async def score(self, query: str, passages: Sequence[str]) -> list[float]:
        if self._busy:
            raise RerankerBusyError("reranker busy")
        self._busy = True
        fut = self.pool.submit(_predict, [(query, p[:PASSAGE_CHARS]) for p in passages])
        fut.add_done_callback(lambda _f: setattr(self, "_busy", False))
        # shield: a caller timeout must not mark the job done while the worker still runs
        return await asyncio.shield(asyncio.wrap_future(fut))

    def close(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)


def _load(model_name: str) -> ProcessReranker | None:
    try:
        import sentence_transformers  # noqa: F401 - availability check only
    except ImportError:
        logger.info("sentence-transformers not installed; reranking disabled (RRF order kept)")
        return None
    try:
        reranker = ProcessReranker(model_name)
        reranker.warm()
        return reranker
    except Exception as exc:  # noqa: BLE001 - model download/load failure must not break RAG
        logger.warning("reranker unavailable", extra={"model": model_name, "error": repr(exc)})
        return None


class BackgroundReranker:
    """Loads the cross-encoder in a daemon thread; `ready()` never blocks."""

    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self._model: Reranker | None = None
        self._done = threading.Event()
        threading.Thread(target=self._run, name="reranker-loader", daemon=True).start()

    def _run(self) -> None:
        self._model = _load(self.model_name)
        self._done.set()
        if self._model:
            logger.info("reranker ready", extra={"model": self.model_name})

    def ready(self) -> Reranker | None:
        return self._model if self._done.is_set() else None

    def wait(self, timeout: float | None = None) -> Reranker | None:
        self._done.wait(timeout)
        return self._model


_holders: dict[str, BackgroundReranker] = {}


def start_reranker(model_name: str) -> BackgroundReranker:
    if model_name not in _holders:
        _holders[model_name] = BackgroundReranker(model_name)
    return _holders[model_name]


def load_reranker(model_name: str, timeout: float | None = None) -> Reranker | None:
    """Blocking load (scripts/evals): start or join the background load and wait."""
    return start_reranker(model_name).wait(timeout)
