"""Filings RAG eval over the SYNTHETIC KALPA corpus: retrieval, answers, citations, RAGAS."""

import asyncio
import re
from pathlib import Path
from typing import Any

import pymupdf
import yaml
from conftest import record, requires_openai

from app.agents.base import AgentDeps
from app.agents.filings_rag import run as filings_run
from app.config import get_settings
from app.llm import openai_llm
from app.rag.embeddings import build_embedder
from app.rag.rerank import load_reranker
from app.rag.ingest import ManifestEntry, SourceDoc, ingest_document
from app.rag.semantic_cache import NullCache
from app.rag.store import LocalFilingsStore
from app.services.inprocess_toolbox import InProcessToolbox

DATA = Path(__file__).parent / "datasets"
CORPUS = yaml.safe_load((DATA / "rag_corpus.yaml").read_text(encoding="utf-8"))
QA = yaml.safe_load((DATA / "rag_qa.yaml").read_text(encoding="utf-8"))["questions"]
CITE = re.compile(r"\[[^\]]*\]")
RAGAS_ERRORS: list[str] = []
EVAL_CHUNK_TOKENS, EVAL_CHUNK_OVERLAP = 150, 20


def with_header(h: dict[str, Any]) -> str:
    """The source exactly as the generator saw it: title, period and pages + text."""
    period = (f"Q{h['quarter']} " if h.get("quarter") else "") + (
        f"FY{h['fiscal_year'] % 100:02d}" if h.get("fiscal_year") else "")
    header = f"{h['doc_title']} ({period}), pages {h['page_start']}-{h['page_end']}:"
    return header + "\n" + h["content"]


def norm(text: str) -> str:
    return text.replace(",", "").lower()


def write_pdf(path: Path, pages: list[str]) -> None:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        assert page.insert_textbox(pymupdf.Rect(50, 60, 545, 780), text, fontsize=11) >= 0
    doc.save(path)
    doc.close()


async def build_store(tmp: Path) -> tuple[LocalFilingsStore, dict[str, str]]:
    store = LocalFilingsStore(tmp / "index.json")
    embedder = build_embedder()
    titles: dict[str, str] = {}
    for d in CORPUS["documents"]:
        pdf = tmp / f"{d['key']}.pdf"
        write_pdf(pdf, d["pages"])
        entry = ManifestEntry(symbol=CORPUS["symbol"], doc_type=d["doc_type"], title=d["title"],
                              fiscal_year=d.get("fiscal_year"), quarter=d.get("quarter"))
        # The synthetic pages are ~100 tokens, so chunks are scaled down (150/20) to keep
        # production's ratio (one chunk ~ one page); 800-token chunks would make each whole
        # document a single chunk and retrieval trivially "perfect".
        await ingest_document(SourceDoc(entry=entry, local_path=pdf), store, embedder,
                              EVAL_CHUNK_TOKENS, EVAL_CHUNK_OVERLAP)
        titles[d["key"]] = d["title"]
    return store, titles


def all_hits(evidence: dict[str, Any]) -> list[dict[str, Any]]:
    """The agent's own ordered source list (what the generator actually saw)."""
    sources = evidence.get("sources")
    return sources if isinstance(sources, list) else []


async def ragas_scores(rows: list[dict[str, Any]]) -> tuple[float, float]:
    from openai import AsyncOpenAI
    from ragas.llms import llm_factory
    from ragas.metrics.collections import ContextPrecision, Faithfulness

    key = get_settings().openai_api_key.get_secret_value()  # type: ignore[union-attr]
    llm = llm_factory(
        "gpt-4o-mini", client=AsyncOpenAI(api_key=key, timeout=90, max_retries=4)
    )
    faith, cprec = Faithfulness(llm=llm), ContextPrecision(llm=llm)
    sem = asyncio.Semaphore(3)
    errors: list[str] = []

    async def score(r: dict[str, Any]) -> tuple[float | None, float | None]:
        async with sem:
            try:
                f = await faith.ascore(user_input=r["q"], response=r["answer_plain"],
                                       retrieved_contexts=r["contexts"])
                c = await cprec.ascore(user_input=r["q"], reference=r["reference"],
                                       retrieved_contexts=r["contexts"])
            except Exception as exc:  # noqa: BLE001 - a judge failure is reported, not fatal
                errors.append(f"{r['q']}: {type(exc).__name__}")
                return None, None
        return f.value, c.value

    scored = await asyncio.gather(*(score(r) for r in rows))
    fs = [f for f, _ in scored if f is not None]
    cs = [c for _, c in scored if c is not None]
    RAGAS_ERRORS[:] = errors
    return sum(fs) / max(len(fs), 1), sum(cs) / max(len(cs), 1)


@requires_openai
async def test_filings_rag_quality(live_mcp_deps: Any, tmp_path: Path) -> None:
    from mcp_servers.filings.server import mcp as filings

    store, titles = await build_store(tmp_path)
    # Same reranker as production when the `rerank` extra is installed (else RRF order).
    reranker = load_reranker(get_settings().reranker_model)
    live_mcp_deps.override(filings_store=store, embedder=build_embedder(), reranker=reranker,
                           answer_cache=NullCache())
    deps = AgentDeps(toolbox=InProcessToolbox([filings]), llm=openai_llm)
    sem = asyncio.Semaphore(6)

    async def one(item: dict[str, Any]) -> dict[str, Any]:
        async with sem:
            f = await filings_run({"query": item["q"], "intent": "filings_qa",
                                   "entities": {"symbols": [CORPUS["symbol"]]}}, deps)
        return {"item": item, "finding": f}

    results = await asyncio.gather(*(one(q) for q in QA))
    hit_n = hit_ok = ans_ok = cite_n = cite_ok = 0
    ragas_rows, misses = [], []
    for r in results:
        item, f = r["item"], r["finding"]
        out = f.output or {}
        answer = out.get("answer", "")
        hits = all_hits(f.evidence)
        if item.get("answerable", True):
            title = titles[item["doc"]]
            hit_n += 1
            hit = any(h["doc_title"] == title and h["page_start"] <= item["page"] <= h["page_end"]
                      for h in hits)
            hit_ok += hit
            correct = bool(out.get("answer_found")) and all(
                norm(k) in norm(answer) for k in item["keywords"])
            cite_n += 1
            cited = any(c["title"] == title and c["page_start"] <= item["page"] <= c["page_end"]
                        for c in out.get("citations", []))
            cite_ok += cited
            ragas_rows.append({"q": item["q"], "answer_plain": CITE.sub("", answer).strip(),
                               "contexts": [with_header(h) for h in hits] or [""],
                               "reference": item["reference"]})
        else:
            correct = f.status == "ok" and not out.get("answer_found")
        ans_ok += correct
        if not correct:
            misses.append({"q": item["q"], "status": f.status, "answer": answer[:300],
                           "reason": f.reason})
    methods = [str((r["finding"].evidence.get("search") or {}).get("method", "")) for r in results]
    faithfulness, context_precision = await ragas_scores(ragas_rows)
    metrics = {
        "rag_n": len(QA),
        "rag_retrieval_hit_rate": hit_ok / max(hit_n, 1),
        "rag_answer_correctness": ans_ok / len(QA),
        "rag_citation_accuracy": cite_ok / max(cite_n, 1),
        "ragas_faithfulness": faithfulness,
        "ragas_context_precision": context_precision,
        "ragas_judge_errors": len(RAGAS_ERRORS),
        "rag_reranker": 1 if reranker else 0,
        "rag_rerank_applied_rate": sum(m.endswith("+rerank") for m in methods) / len(methods),
    }
    failures = record("rag", metrics, {"misses": misses})
    assert not failures, failures
