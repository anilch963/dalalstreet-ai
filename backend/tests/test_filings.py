from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mcp.server.fastmcp.exceptions import ToolError

from app.agents.base import AgentDeps
from app.agents.filings_rag import render_citations
from app.agents.filings_rag import run as filings_run
from app.rag.semantic_cache import NullCache
from app.schemas.filings_rag import FilingCitation, FilingsAnswerLLM
from mcp_servers.filings.server import mcp as filings
from tests.agent_fakes import FILING_HITS, FakeLLM, FakeToolbox, all_structured, filings_handlers
from tests.fakes import structured
from tests.rag_fakes import HashEmbedder
from tests.test_api_analyze import parse_sse, use_fakes
from tests.test_rag import seeded_store

# --- MCP tools ---------------------------------------------------------------------------


@pytest.fixture
async def fdeps(mcp_deps: Any, tmp_path: Path) -> Any:
    mcp_deps.override(
        filings_store=await seeded_store(tmp_path),
        embedder=HashEmbedder(),
        reranker=None,
        answer_cache=NullCache(),
    )
    return mcp_deps


async def test_vector_search_tool_filters_and_cites_pages(fdeps: Any) -> None:
    r = structured(
        await filings.call_tool("vector_search", {"query": "deal wins", "symbol": "tcs", "k": 2})
    )
    assert r["method"] == "hybrid(vector+fts)+rrf" and len(r["hits"]) == 2
    top = r["hits"][0]
    assert top["symbol"] == "TCS" and top["page_start"] == 1 and top["doc_title"]
    with pytest.raises(ToolError):
        await filings.call_tool("vector_search", {"query": "  "})


async def test_get_and_list_documents(fdeps: Any) -> None:
    docs = structured(await filings.call_tool("list_documents", {"symbol": "TCS"}))
    assert [d["title"] for d in docs] == ["TCS Q2 FY27 call"]
    d = structured(await filings.call_tool("get_document", {"doc_id": docs[0]["id"], "page": 2}))
    assert [c["page_start"] for c in d["chunks"]] == [2]
    with pytest.raises(ToolError, match="not found"):
        await filings.call_tool("get_document", {"doc_id": 999})


async def test_cache_tools_fail_open(fdeps: Any) -> None:
    r = structured(await filings.call_tool("answer_cache_lookup", {"question": "q"}))
    assert r == {"hit": False, "answer": None}


# --- agent -------------------------------------------------------------------------------


def agent(answer: FilingsAnswerLLM | None = None, cache: dict[str, Any] | None = None) -> Any:
    structured_out = all_structured()
    if answer:
        structured_out["FilingsAnswerLLM"] = answer
    tb = FakeToolbox(filings_handlers(cache))
    return AgentDeps(toolbox=tb, llm=FakeLLM(structured=structured_out)), tb


def qa(question: str = "What did TCS management say about deal wins?") -> dict[str, Any]:
    return {"query": question, "intent": "filings_qa", "entities": {"symbols": ["TCS"]}}


async def test_answer_markers_become_doc_page_citations() -> None:
    deps, tb = agent()
    f = await filings_run(qa(), deps)
    assert f.status == "ok" and f.output
    ans = f.output["answer"]
    assert "[TCS Q2 FY27 Earnings Call Transcript, p. 4]" in ans
    assert "[TCS Q2 FY27 Earnings Call Transcript, pp. 5–6]" in ans
    assert "[9]" not in ans  # marker for a source that does not exist is dropped
    assert [c["n"] for c in f.output["citations"]] == [1, 2]
    assert f.citations[0].page == 4 and f.citations[0].doc_id == 7
    assert tb.called("vector_search")[0] == {"query": qa()["query"], "symbol": "TCS", "k": 8}
    assert tb.called("answer_cache_store")  # good answers are cached


async def test_cache_hit_skips_search_and_llm() -> None:
    cache: dict[str, Any] = {}
    deps, _ = agent(cache=cache)
    await filings_run(qa(), deps)
    deps2, tb2 = agent(cache=cache)
    f = await filings_run(qa(), deps2)
    assert f.output and f.output["cached"] is True
    assert not tb2.called("vector_search") and deps2.llm.structured_calls == []


async def test_uncited_answer_is_not_trusted() -> None:
    deps, tb = agent(FilingsAnswerLLM(answer_found=True, answer="Deal wins were great."))
    f = await filings_run(qa(), deps)
    assert f.output and f.output["answer_found"] is False and f.output["citations"] == []
    assert "do not clearly answer" in f.output["answer"]
    assert not tb.called("answer_cache_store")


async def test_deep_dive_uses_focused_query_and_no_hits_fails() -> None:
    deps, tb = agent()
    await filings_run(
        {"query": "Analyse TCS", "intent": "stock_deep_dive", "entities": {"symbols": ["TCS"]}},
        deps,
    )
    assert tb.called("vector_search")[0]["query"].startswith("TCS: management commentary")
    empty = FakeToolbox({**filings_handlers(), "vector_search": lambda **k: {"hits": []}})
    f = await filings_run(qa(), AgentDeps(toolbox=empty, llm=FakeLLM()))
    assert f.status == "failed" and "no filings indexed for TCS" in (f.reason or "")


def test_render_citations() -> None:
    c = {1: FilingCitation(n=1, doc_id=1, title="A" * 60, page_start=3, page_end=3)}
    out = render_citations("Growth was strong [1]. Margins fell [4].", c)
    assert out == f"Growth was strong [{'A' * 47}…, p. 3]. Margins fell."


# --- API ---------------------------------------------------------------------------------


def test_filings_ask_streams_cited_report(client: TestClient) -> None:
    use_fakes(client)
    r = client.post(
        "/api/v1/filings/ask",
        json={"symbol": "TCS", "question": "What did TCS say about deal wins?"},
    )
    events = parse_sse(r.text)
    assert next(d for e, d in events if e == "routed")["intent"] == "filings_qa"
    report = next(d for e, d in events if e == "report")
    assert any(c.get("doc_id") == 7 and c.get("page") == 4 for c in report["citations"])


def test_document_file_only_serves_files_inside_filings_dir(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.config import get_settings

    inside = tmp_path / "filings" / "TCS" / "x.pdf"
    inside.parent.mkdir(parents=True)
    inside.write_bytes(b"%PDF-1.4 test")
    outside = tmp_path / "secret.pdf"
    outside.write_bytes(b"%PDF-1.4 secret")
    monkeypatch.setenv("FILINGS_DIR", str(tmp_path / "filings"))
    get_settings.cache_clear()
    paths = {1: str(inside), 2: str(outside)}
    client.app.state.toolbox = FakeToolbox(
        {  # type: ignore[attr-defined]
            "get_document": lambda doc_id, page=None: {
                "document": {"local_path": paths.get(doc_id)},
                "chunks": [],
            },
        }
    )
    ok = client.get("/api/v1/filings/documents/1/file")
    assert ok.status_code == 200 and ok.headers["content-type"] == "application/pdf"
    assert client.get("/api/v1/filings/documents/2/file").status_code == 404


async def test_latest_period_is_searched_and_ordered_first() -> None:
    older = {**FILING_HITS[0], "chunk_id": 50, "quarter": 1, "doc_title": "TCS Q1 FY27 call"}
    calls: list[dict[str, Any]] = []

    def search(query: str, symbol: str | None = None, k: int = 8, **kw: Any) -> dict[str, Any]:
        calls.append(kw)
        return {"hits": FILING_HITS[:1] if kw.get("quarter") == 2 else [older], "method": "h"}

    handlers = {
        **filings_handlers(),
        "vector_search": search,
        "list_documents": lambda symbol=None: [
            {"fiscal_year": 2027, "quarter": 1},
            {"fiscal_year": 2027, "quarter": 2},
        ],
    }
    deps = AgentDeps(toolbox=FakeToolbox(handlers), llm=FakeLLM(structured=all_structured()))
    f = await filings_run(qa(), deps)
    assert {
        "fiscal_year": 2027,
        "quarter": 2,
        "rerank": False,
    } in calls  # targeted latest-period search
    titles = [c["title"] for c in (f.output or {}).get("citations", [])]
    assert "TCS Q2 FY27 Earnings Call Transcript" in titles  # latest period made it in
    calls.clear()
    await filings_run(qa("What did TCS say about deal wins in Q1 FY27?"), deps)
    assert calls == [{}]  # explicit period in the question: no recency boost


async def test_semantic_cache_fails_fast_without_redis() -> None:
    import time

    from app.rag.semantic_cache import RedisVLAnswerCache

    cache = RedisVLAnswerCache("redis://127.0.0.1:1/0", "sk-test", "m", 60, 0.1)
    t0 = time.perf_counter()
    assert await cache.lookup("q", "TCS") is None
    await cache.store("q", "TCS", {"a": 1})  # cooldown: no second connection attempt
    assert time.perf_counter() - t0 < 5 and not cache._ok()
