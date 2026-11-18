"""Hybrid retrieval: vector + keyword candidates -> reciprocal rank fusion -> rerank."""

import asyncio

from app.rag.embeddings import Embedder
from app.rag.rerank import Reranker, RerankerBusyError
from app.rag.store import FilingsStore
from app.rag.types import ChunkHit, SearchFilters, SearchResult

RRF_K = 60


def reciprocal_rank_fusion(
    vector: list[ChunkHit], keyword: list[ChunkHit], k: int = RRF_K
) -> list[ChunkHit]:
    """score(d) = Σ 1/(k + rank) over the lists d appears in (ranks are 1-based)."""
    fused: dict[int, ChunkHit] = {}
    scores: dict[int, float] = {}
    for kind, hits in (("vector", vector), ("keyword", keyword)):
        for rank, h in enumerate(hits, start=1):
            hit = fused.setdefault(h.chunk_id, h.model_copy())
            if kind == "vector":
                hit.vector_rank = rank
            else:
                hit.keyword_rank = rank
            scores[h.chunk_id] = scores.get(h.chunk_id, 0.0) + 1.0 / (k + rank)
    out = []
    for cid, hit in fused.items():
        hit.score = round(scores[cid], 6)
        out.append(hit)
    return sorted(out, key=lambda h: -h.score)


RERANK_CHAR_BUDGET = 9000  # total passage chars per rerank call (CPU cost ~ chars)
RERANK_MAX_POOL = 16


def rerank_candidates(fused: list[ChunkHit], min_pool: int) -> list[ChunkHit]:
    """Adaptive pool: as many top candidates as fit the char budget (short chunks -> deeper
    pool, long chunks -> shallower), never fewer than `min_pool`."""
    from app.rag.rerank import PASSAGE_CHARS

    pool, used = [], 0
    for h in fused[:RERANK_MAX_POOL]:
        cost = min(len(h.content), PASSAGE_CHARS)
        if len(pool) >= min_pool and used + cost > RERANK_CHAR_BUDGET:
            break
        pool.append(h)
        used += cost
    return pool


async def hybrid_search(
    store: FilingsStore,
    embedder: Embedder,
    query: str,
    filters: SearchFilters,
    k: int = 8,
    candidates: int = 30,
    reranker: Reranker | None = None,
    rerank_pool: int = 8,
    rerank_timeout_s: float = 6.0,
) -> SearchResult:
    [qvec] = await embedder.embed([query])
    vector, keyword = await asyncio.gather(
        store.vector_search(qvec, filters, candidates),
        store.keyword_search(query, filters, candidates),
    )
    fused = reciprocal_rank_fusion(vector, keyword)
    method = "hybrid(vector+fts)+rrf"
    breaker = getattr(reranker, "breaker", None)
    if reranker is not None and breaker is not None and not breaker.available():
        method += "+rerank_skipped"
        reranker = None
    if reranker is not None and fused:
        pool = rerank_candidates(fused, rerank_pool)
        try:
            # Cross-encoder latency depends on hardware; never let it blow the agent budget.
            scores = await asyncio.wait_for(
                reranker.score(query, [h.content for h in pool]), timeout=rerank_timeout_s
            )
        except TimeoutError:
            method += "+rerank_timeout"  # keep the RRF order
            if breaker is not None:
                breaker.record(timed_out=True)
        except RerankerBusyError:
            method += "+rerank_busy"  # another request is still scoring: keep the RRF order
        else:
            for h, s in zip(pool, scores, strict=True):
                h.rerank_score = round(s, 6)
            fused = sorted(pool, key=lambda h: -(h.rerank_score or 0.0)) + fused[len(pool) :]
            method += "+rerank"
            if breaker is not None:
                breaker.record(timed_out=False)
    return SearchResult(query=query, filters=filters, hits=fused[:k], method=method)
