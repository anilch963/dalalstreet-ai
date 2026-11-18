import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.rag.ingest import ManifestSource, ingest_all
from app.rag.parse import chunk_pages, count_tokens, parse_pdf
from app.rag.retrieval import hybrid_search, reciprocal_rank_fusion
from app.rag.store import LocalFilingsStore
from app.rag.types import ChunkHit, DocumentMeta, SearchFilters
from tests.rag_fakes import HashEmbedder, ReverseReranker, make_pdf

DEALS = (
    "Management said deal wins were strong this quarter with total contract value of "
    "10 billion dollars. Large deals in banking and retail drove the order book. "
)
MARGINS = "Operating margin expanded on pyramid optimisation and utilisation gains. "


# --- parsing & chunking ---------------------------------------------------------------


def test_parse_pdf_extracts_text_and_whole_tables(tmp_path: Path) -> None:
    pdf = make_pdf(tmp_path / "a.pdf", [DEALS, MARGINS], table_on_page=2)
    pages = parse_pdf(pdf)
    assert [p.page for p in pages] == [1, 2]
    assert "deal wins" in pages[0].text
    assert pages[1].tables and "| Revenue | 73188 | 72275 |" in pages[1].tables[0]
    assert "73188" not in pages[1].text  # table text is not duplicated into prose


def test_chunking_respects_size_overlap_and_pages(tmp_path: Path) -> None:
    long_pages = [DEALS * 30, MARGINS * 25, DEALS * 10]
    pages = parse_pdf(make_pdf(tmp_path / "b.pdf", long_pages, table_on_page=2))
    chunks = chunk_pages(pages, max_tokens=200, overlap=40)
    text = [c for c in chunks if not c.is_table]
    tables = [c for c in chunks if c.is_table]
    assert len(tables) == 1 and tables[0].page_start == tables[0].page_end == 2
    assert all(c.token_count <= 200 for c in text)
    assert text[0].page_start == 1 and text[-1].page_end == 3
    assert any(c.page_start < c.page_end for c in text)  # a chunk spans a page break
    # overlap: the start of chunk i+1 repeats the tail of chunk i
    tail = text[0].content.split()[-5:]
    assert " ".join(tail) in text[1].content
    # re-encoding decoded text can shift a token at slice boundaries
    assert count_tokens(text[1].content) <= 202


# --- local store, RRF, hybrid ---------------------------------------------------------


async def seeded_store(tmp_path: Path) -> LocalFilingsStore:
    from app.rag.types import ChunkIn

    store = LocalFilingsStore(tmp_path / "idx.json")
    emb = HashEmbedder()
    texts = [
        DEALS,
        MARGINS,
        "Attrition fell to 13 percent. Headcount was stable.",
        "Dividend of 11 rupees per share declared.",
    ]
    chunks = [
        ChunkIn(content=t, page_start=i + 1, page_end=i + 1, token_count=count_tokens(t))
        for i, t in enumerate(texts)
    ]
    await store.add_document(
        DocumentMeta(
            symbol="TCS",
            doc_type="concall_transcript",
            title="TCS Q2 FY27 call",
            fiscal_year=2027,
            quarter=2,
            sha256="a" * 64,
        ),
        chunks,
        await emb.embed(texts),
    )
    await store.add_document(
        DocumentMeta(symbol="INFY", doc_type="results", title="INFY Q2", sha256="b" * 64),
        chunks[:1],
        await emb.embed(texts[:1]),
    )
    return store


async def test_local_store_search_filters_and_persistence(tmp_path: Path) -> None:
    store = await seeded_store(tmp_path)
    emb = HashEmbedder()
    [q] = await emb.embed(["deal wins contract value"])
    vec = await store.vector_search(q, SearchFilters(symbol="TCS"), 3)
    assert vec[0].page_start == 1 and {h.symbol for h in vec} == {"TCS"}
    kw = await store.keyword_search("attrition headcount", SearchFilters(), 5)
    assert kw[0].content.startswith("Attrition")
    assert await store.keyword_search("deal", SearchFilters(fiscal_year=2026), 5) == []
    reopened = LocalFilingsStore(tmp_path / "idx.json")
    docs = await reopened.list_documents("TCS")
    assert len(docs) == 1 and docs[0].chunks == 4
    assert [c.page_start for c in await reopened.document_chunks(docs[0].id, page=3)] == [3]
    assert await reopened.find_by_sha("b" * 64) == 2


def hit(cid: int) -> ChunkHit:
    return ChunkHit(
        chunk_id=cid,
        document_id=1,
        doc_title="d",
        symbol="X",
        doc_type="other",
        page_start=1,
        page_end=1,
        content=str(cid),
    )


def test_reciprocal_rank_fusion_rewards_agreement() -> None:
    fused = reciprocal_rank_fusion([hit(1), hit(2), hit(3)], [hit(3), hit(4)])
    assert fused[0].chunk_id == 3  # in both lists
    assert fused[0].vector_rank == 3 and fused[0].keyword_rank == 1
    assert fused[0].score == pytest.approx(1 / 63 + 1 / 61, abs=1e-6)
    assert {h.chunk_id for h in fused} == {1, 2, 3, 4}


async def test_hybrid_search_with_and_without_reranker(tmp_path: Path) -> None:
    store = await seeded_store(tmp_path)
    plain = await hybrid_search(
        store, HashEmbedder(), "deal wins order book", SearchFilters(symbol="TCS"), k=3
    )
    assert plain.method == "hybrid(vector+fts)+rrf"
    assert plain.hits[0].page_start == 1 and plain.hits[0].keyword_rank == 1
    reranked = await hybrid_search(
        store,
        HashEmbedder(),
        "deal wins order book",
        SearchFilters(symbol="TCS"),
        k=3,
        reranker=ReverseReranker(),
    )
    assert reranked.method.endswith("+rerank")
    assert reranked.hits[0].chunk_id != plain.hits[0].chunk_id
    assert reranked.hits[0].rerank_score is not None


# --- ingestion ---------------------------------------------------------------------------


async def test_manifest_ingest_local_and_url_with_dedupe(tmp_path: Path) -> None:
    filings = tmp_path / "filings"
    make_pdf(filings / "TCS" / "q2_call.pdf", [DEALS, MARGINS])
    pdf_bytes = make_pdf(tmp_path / "remote.pdf", [MARGINS * 3]).read_bytes()
    (filings / "manifest.yaml").write_text(
        "documents:\n"
        "  - {symbol: TCS, doc_type: concall_transcript, title: TCS Q2 FY27 call,"
        " fiscal_year: 2027, quarter: 2, path: TCS/q2_call.pdf}\n"
        "  - {symbol: infy.ns, doc_type: results, title: INFY results,"
        " url: 'https://ex.test/infy.pdf'}\n"
        "  - {symbol: TCS, title: Broken, url: 'https://ex.test/notpdf'}\n"
        "  - {symbol: TCS, title: Missing, path: TCS/nope.pdf}\n",
        encoding="utf-8",
    )

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith(".pdf"):
            return httpx.Response(200, content=pdf_bytes)
        return httpx.Response(200, text="<html>blocked</html>")

    store = LocalFilingsStore(tmp_path / "idx.json")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        src = ManifestSource(filings, client)
        stats = await ingest_all(src, store, HashEmbedder(), 200, 40)
        again = await ingest_all(src, store, HashEmbedder(), 200, 40)
    assert stats.ingested == 2 and stats.seen == 2 and stats.chunks >= 2
    assert again.ingested == 0 and again.skipped_existing == 2
    docs = await store.list_documents()
    assert {d.symbol for d in docs} == {"TCS", "INFY"}
    infy = next(d for d in docs if d.symbol == "INFY")
    assert infy.source_url == "https://ex.test/infy.pdf"
    assert await asyncio.to_thread(Path(infy.local_path or "").exists)


async def test_slow_reranker_falls_back_to_rrf_order(tmp_path: Path) -> None:
    class SlowReranker(ReverseReranker):
        async def score(self, query: str, passages: Any) -> list[float]:
            await asyncio.sleep(1)
            return await super().score(query, passages)

    store = await seeded_store(tmp_path)
    plain = await hybrid_search(store, HashEmbedder(), "deal wins", SearchFilters(), k=3)
    slow = await hybrid_search(
        store,
        HashEmbedder(),
        "deal wins",
        SearchFilters(),
        k=3,
        reranker=SlowReranker(),
        rerank_timeout_s=0.05,
    )
    assert slow.method.endswith("+rerank_timeout")
    assert [h.chunk_id for h in slow.hits] == [h.chunk_id for h in plain.hits]


def test_rerank_pool_adapts_to_chunk_length() -> None:
    from app.rag.retrieval import rerank_candidates

    def h(i: int, n: int) -> ChunkHit:
        return ChunkHit(
            chunk_id=i,
            document_id=1,
            doc_title="d",
            symbol="X",
            doc_type="o",
            page_start=1,
            page_end=1,
            content="x" * n,
        )

    assert len(rerank_candidates([h(i, 500) for i in range(30)], 8)) == 16  # short: deep
    assert len(rerank_candidates([h(i, 5000) for i in range(30)], 8)) == 9  # long: shallow


async def test_busy_cross_encoder_is_skipped_not_queued() -> None:
    import threading

    from app.rag.rerank import CrossEncoderReranker, RerankerBusyError

    gate = threading.Event()

    class SlowModel:
        def predict(self, pairs: Any) -> list[float]:
            gate.wait(2)
            return [0.0] * len(pairs)

    r = CrossEncoderReranker(SlowModel())
    first = asyncio.ensure_future(r.score("q", ["a"]))
    await asyncio.sleep(0.05)
    with pytest.raises(RerankerBusyError):
        await r.score("q", ["b"])  # immediately, without waiting for the first
    gate.set()
    assert await first == [0.0]
    assert await r.score("q", ["c"]) == [0.0]  # lock released afterwards


async def test_process_reranker_scores_out_of_process_and_skips_when_busy() -> None:
    from app.rag.rerank import ProcessReranker, RerankerBusyError
    from tests.rag_fakes import fake_cross_encoder

    r = ProcessReranker("fake", factory=fake_cross_encoder)
    try:
        await asyncio.to_thread(r.warm, 60)
        assert await r.score("q", ["aa", "a"]) == [2.0, 1.0]
        slow = asyncio.ensure_future(r.score("slow", ["x"]))
        await asyncio.sleep(0.1)
        with pytest.raises(RerankerBusyError):
            await r.score("q", ["b"])
        # a caller-side timeout returns promptly: the event loop is never blocked
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.shield(slow), timeout=0.1)
        assert await slow == [1.0]
    finally:
        r.close()


async def test_breaker_stops_calling_a_reranker_that_keeps_timing_out(tmp_path: Path) -> None:
    from app.rag.rerank import RerankBreaker

    class Slow(ReverseReranker):
        calls = 0

        def __init__(self) -> None:
            self.breaker = RerankBreaker(max_timeouts=2, cooldown_s=600)

        async def score(self, query: str, passages: Any) -> list[float]:
            Slow.calls += 1
            await asyncio.sleep(1)
            return [0.0] * len(passages)

    store, slow = await seeded_store(tmp_path), Slow()
    methods = [
        (
            await hybrid_search(
                store, HashEmbedder(), "deal", SearchFilters(), reranker=slow, rerank_timeout_s=0.02
            )
        ).method
        for _ in range(3)
    ]
    assert [m.rsplit("+", 1)[1] for m in methods] == [
        "rerank_timeout",
        "rerank_timeout",
        "rerank_skipped",
    ]
    assert Slow.calls == 2
