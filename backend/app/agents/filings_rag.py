"""Filings RAG agent: hybrid search over filings -> cited answer [document, page]."""

import re
from typing import Any

from app.agents.base import AgentDeps, call_tool, interpret
from app.schemas.common import Citation, Finding, Intent
from app.schemas.filings_rag import FilingCitation, FilingsAnswer, FilingsAnswerLLM

NAME = "filings_rag"
K = 8
LATEST_K = 4
MARKER = re.compile(r"\[(\d{1,2})\]")
PERIOD_IN_QUESTION = re.compile(r"\b(Q[1-4]|FY\s?\d{2,4}|20\d{2}|quarter ended)\b", re.I)

# For broad intents, ask the filings a focused question instead of "Analyse TCS".
INTENT_QUERIES = {
    Intent.STOCK_DEEP_DIVE: "management commentary on business outlook, demand, guidance and "
    "key risks",
    Intent.STOCK_FUNDAMENTAL: "management commentary on margins, capital allocation, balance "
    "sheet and growth",
    Intent.RESULTS_PREVIEW: "latest quarterly results highlights, guidance and management "
    "outlook for the next quarter",
}


def short_title(title: str, limit: int = 48) -> str:
    return title if len(title) <= limit else title[: limit - 1] + "…"


def page_label(c: FilingCitation) -> str:
    return (
        f"p. {c.page_start}" if c.page_start == c.page_end else f"pp. {c.page_start}–{c.page_end}"
    )


def render_citations(answer: str, cites: dict[int, FilingCitation]) -> str:
    """[n] -> [Title, p. X]; markers pointing at unknown sources are removed."""

    def sub(m: re.Match[str]) -> str:
        c = cites.get(int(m.group(1)))
        return f"[{short_title(c.title)}, {page_label(c)}]" if c else ""

    return re.sub(r"\s+([.,;])", r"\1", MARKER.sub(sub, answer)).strip()


async def run(inputs: dict[str, Any], deps: AgentDeps) -> Finding:
    ent = inputs["entities"]
    symbol = (ent.get("symbols") or [None])[0]
    intent = Intent(inputs.get("intent", "filings_qa"))
    question = INTENT_QUERIES.get(intent, inputs["query"])
    if intent in INTENT_QUERIES and symbol:
        question = f"{symbol}: {question}"
    evidence: dict[str, Any] = {}
    tb = deps.toolbox

    cached = await call_tool(
        tb, evidence, "cache", "answer_cache_lookup", {"question": question, "symbol": symbol}
    )
    if cached and cached.get("hit") and cached.get("answer"):
        ans = FilingsAnswer.model_validate({**cached["answer"], "cached": True})
        return _finding(ans, evidence)

    res = await call_tool(
        tb, evidence, "search", "vector_search", {"query": question, "symbol": symbol, "k": K}
    )
    hits: list[dict[str, Any]] = (res or {}).get("hits", [])
    hits = await _with_latest_period(tb, evidence, question, symbol, hits)
    evidence["sources"] = hits  # the exact, ordered sources the answer was generated from
    if not hits:
        err = (
            evidence.get("search", {}).get("error")
            if isinstance(evidence.get("search"), dict)
            else None
        )
        who = f" for {symbol}" if symbol else ""
        return Finding(
            agent=NAME, status="failed", reason=err or f"no filings indexed{who}", evidence=evidence
        )

    sources = [
        {
            "n": i,
            "title": h["doc_title"],
            "doc_type": h["doc_type"],
            "period": (f"Q{h['quarter']} " if h.get("quarter") else "")
            + (f"FY{h['fiscal_year'] % 100:02d}" if h.get("fiscal_year") else ""),
            "pages": f"{h['page_start']}-{h['page_end']}",
            "text": h["content"][:3500],
        }
        for i, h in enumerate(hits, start=1)
    ]
    llm = await interpret(deps, NAME, FilingsAnswerLLM, question, {"sources": sources}, 32000)
    by_n = {
        i: FilingCitation(
            n=i,
            doc_id=h["document_id"],
            title=h["doc_title"],
            page_start=h["page_start"],
            page_end=h["page_end"],
            url=h.get("source_url"),
        )
        for i, h in enumerate(hits, start=1)
    }
    used = sorted({int(n) for n in MARKER.findall(llm.answer)} & set(by_n))
    cites = {n: by_n[n] for n in used}
    # An "answer" that cites nothing is not trusted: report it as not found.
    found = llm.answer_found and bool(cites)
    text = (
        render_citations(llm.answer, cites)
        if found or not llm.answer_found
        else "The filings excerpts retrieved do not clearly answer this question."
    )
    answer = FilingsAnswer(
        question=question,
        symbol=symbol,
        answer_found=found,
        answer=text,
        citations=list(cites.values()),
        confidence=llm.confidence,
        retrieval=(res or {}).get("method", "hybrid"),
    )
    if found:
        await call_tool(
            tb,
            evidence,
            "cache_store",
            "answer_cache_store",
            {
                "question": question,
                "symbol": symbol,
                "answer": answer.model_dump(mode="json", exclude={"cached"}),
            },
        )
    return _finding(answer, evidence)


def _period_key(h: dict[str, Any]) -> tuple[int, int]:
    return (h.get("fiscal_year") or 0, h.get("quarter") or 0)


async def _with_latest_period(
    tb: Any,
    evidence: dict[str, Any],
    question: str,
    symbol: str | None,
    hits: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """If the question names no period, make sure the newest filed period is represented
    (relevance ranking alone can miss it). Sources stay in relevance order; each carries
    its period, and the prompt asks the model to lead with the most recent one."""
    if not symbol or PERIOD_IN_QUESTION.search(question):
        return hits
    docs = await call_tool(tb, evidence, "documents", "list_documents", {"symbol": symbol})
    periods = [_period_key(d) for d in docs or [] if d.get("fiscal_year")]
    if not periods:
        return hits
    fy, q = max(periods)
    # Coverage top-up only: skip the (CPU-heavy) cross-encoder for this second search.
    args: dict[str, Any] = {
        "query": question,
        "symbol": symbol,
        "k": LATEST_K,
        "fiscal_year": fy,
        "rerank": False,
    }
    if q:
        args["quarter"] = q
    latest = await call_tool(tb, evidence, "search_latest", "vector_search", args)
    # Keep relevance order; append latest-period hits that the main search missed.
    merged: dict[int, dict[str, Any]] = {}
    for h in [*hits, *(latest or {}).get("hits", [])]:
        merged.setdefault(h["chunk_id"], h)
    return list(merged.values())[: K + LATEST_K]


def _finding(ans: FilingsAnswer, evidence: dict[str, Any]) -> Finding:
    return Finding(
        agent=NAME,
        status="ok",
        output=ans.model_dump(mode="json"),
        evidence=evidence,
        citations=[
            Citation(
                source="filings",
                title=c.title,
                url=c.url,
                page=c.page_start,
                doc_id=c.doc_id,
                agent=NAME,
            )
            for c in ans.citations
        ],
    )
