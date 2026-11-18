"""Report Synthesizer: streamed markdown narrative + structured report assembled in code."""

import re
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig

from app.agents.base import AgentDeps, load_prompt, to_json
from app.schemas.common import DISCLAIMER, Citation, Intent, Metric
from app.schemas.synthesizer import DataGap, Report, ReportSection

NAME = "synthesizer"
STREAM_TAG = "synthesizer_stream"

SECTION_TITLES = {
    "market_data": "Price action",
    "technical": "Technicals",
    "fundamental": "Fundamentals",
    "quarterly_results": "Quarterly results",
    "sector": "Sector",
    "india_news": "News",
    "sentiment": "Sentiment",
    "fii_dii_flow": "Institutional flows",
    "global_macro": "Global macro",
    "geo_risk": "Geopolitical & regional risk",
    "filings_rag": "From company filings",
    "risk_scorer": "Risk score",
    "alert": "Alert",
}
INTENT_TITLES = {
    Intent.STOCK_DEEP_DIVE: "Stock deep dive",
    Intent.STOCK_TECHNICAL: "Technical view",
    Intent.STOCK_FUNDAMENTAL: "Fundamental view",
    Intent.RESULTS_PREVIEW: "Results preview",
    Intent.SECTOR_ANALYSIS: "Sector analysis",
    Intent.INDEX_MOVE: "Market move",
    Intent.NEWS_SENTIMENT: "News & sentiment",
    Intent.FLOWS: "Institutional flows",
    Intent.MACRO_GEOPOLITICS: "Macro & geopolitics",
    Intent.FILINGS_QA: "Filings Q&A",
    Intent.ALERT_SETUP: "Alert setup",
    Intent.GENERAL: "Market answer",
}
_DISCLAIMER_RE = re.compile(r"\n*[-*_]*\s*\*?for educational purposes only.*$", re.I | re.S)


def section_summary(output: dict[str, Any]) -> str:
    if "summary" in output and isinstance(output["summary"], str):
        return output["summary"]
    if "answer" in output and isinstance(output["answer"], str):
        return output["answer"]
    if "analyses" in output:
        return "\n".join(f"{a.get('symbol')}: {a.get('summary', '')}" for a in output["analyses"])
    return to_json(output, 600)


def brief(state: dict[str, Any]) -> dict[str, Any]:
    """What the LLM sees: interpretations + metrics, never raw evidence (token budget)."""
    findings = state.get("findings") or {}
    ok = {
        name: {"output": f.get("output"), "metrics": f.get("metrics", [])}
        for name, f in findings.items()
        if f.get("status") == "ok"
    }
    gaps = [
        {"agent": n, "status": f["status"], "reason": f.get("reason")}
        for n, f in findings.items()
        if f.get("status") != "ok"
    ]
    return {
        "intent": state.get("intent"),
        "entities": state.get("entities"),
        "findings": ok,
        "data_gaps": gaps,
    }


def title_for(state: dict[str, Any]) -> str:
    ent = state.get("entities") or {}
    subject = ", ".join(ent.get("symbols") or []) or ent.get("sector") or ent.get("index") or ""
    kind = INTENT_TITLES.get(Intent(state.get("intent", "general")), "Analysis")
    return f"{subject} — {kind}" if subject else kind


def assemble(state: dict[str, Any], narrative: str) -> Report:
    findings = state.get("findings") or {}
    sections, metrics, gaps = [], [], []
    for name, f in findings.items():
        if f.get("status") == "ok" and f.get("output"):
            sections.append(
                ReportSection(
                    agent=name,
                    title=SECTION_TITLES.get(name, name),
                    summary=section_summary(f["output"]),
                )
            )
            metrics += [Metric.model_validate(m) for m in f.get("metrics", [])]
        elif f.get("status") != "ok":
            gaps.append(DataGap(agent=name, status=f["status"], reason=f.get("reason")))
    citations: list[Citation] = []
    seen: set[tuple[Any, ...]] = set()
    for c in [
        *(state.get("citations") or []),
        *(c for f in findings.values() for c in f.get("citations", [])),
    ]:
        cit = Citation.model_validate(c)
        key = (cit.source, cit.title, cit.url, cit.page)
        if key not in seen:
            seen.add(key)
            citations.append(cit)
    body = _DISCLAIMER_RE.sub("", narrative.strip()).rstrip()
    ent = state.get("entities") or {}
    return Report(
        title=title_for(state),
        query=state.get("query", ""),
        intent=state.get("intent", "general"),
        subject={k: ent.get(k) for k in ("symbols", "sector", "index", "timeframe")},
        generated_at=datetime.now(UTC),
        markdown=f"{body}\n\n---\n*{DISCLAIMER}*",
        sections=sections,
        key_metrics=metrics,
        data_gaps=gaps,
        citations=citations,
        notes=list(ent.get("notes") or []),
        revision=int(state.get("revision") or 0),
    )


async def synthesize(
    state: dict[str, Any], deps: AgentDeps, config: RunnableConfig | None = None
) -> Report:
    payload = brief(state)
    corrections = state.get("corrections") or []
    extra = ""
    if corrections:
        extra = "\n\nA fact-check rejected the previous draft. Fix ALL of these:\n- " + "\n- ".join(
            corrections
        )
    messages = [
        SystemMessage(load_prompt(NAME)),
        HumanMessage(
            f"Question: {state.get('query', '')}\n\nFindings (JSON):\n"
            f"{to_json(payload, 24000)}{extra}"
        ),
    ]
    llm = deps.llm("reasoning", streaming=True)
    parts: list[str] = []
    cfg: RunnableConfig = {
        **(config or {}),
        "tags": [*((config or {}).get("tags") or []), STREAM_TAG],
    }
    async for chunk in llm.astream(messages, cfg):
        if isinstance(chunk.content, str):
            parts.append(chunk.content)
    return assemble(state, "".join(parts))


async def synthesizer_node(
    state: dict[str, Any], deps: AgentDeps, config: RunnableConfig | None = None
) -> dict[str, Any]:
    report = await synthesize(state, deps, config)
    return {
        "report": report.model_dump(mode="json"),
        "history": [
            {
                "query": state.get("query"),
                "intent": state.get("intent"),
                "entities": state.get("entities"),
                "title": report.title,
            }
        ],
    }
