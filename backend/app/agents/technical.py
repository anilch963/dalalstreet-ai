"""Technical Analysis agent: ReAct agent over technicals + market-data MCP tools."""

import json
from typing import Any

from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.prebuilt import create_react_agent

from app.agents.base import AgentDeps, call_tool, compact, load_prompt, metric
from app.schemas.common import Citation, Finding, Metric
from app.schemas.technical import TechnicalAnalysis, TechnicalReport

NAME = "technical"
TOOLS = ["compute_indicators", "support_resistance", "get_quote"]
MAX_SYMBOLS = 3
INDICATOR_METRICS = {
    "rsi14": None,
    "macd": None,
    "macd_signal": None,
    "ema20": "INR",
    "ema50": "INR",
    "ema200": "INR",
    "adx14": None,
    "supertrend": "INR",
    "bb_upper": "INR",
    "bb_lower": "INR",
    "volume_vs_avg20": "x",
}


def parse_tool_content(content: Any) -> Any:
    if isinstance(content, list):
        content = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    if isinstance(content, str):
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            return {"error": content}
    return content


def indicator_metrics(
    symbol: str, snap: dict[str, Any], levels: dict[str, Any] | None
) -> list[Metric]:
    out: list[Metric | None] = [
        metric(k, snap.get(k), "compute_indicators", unit, symbol, snap.get("as_of"))
        for k, unit in INDICATOR_METRICS.items()
    ]
    if levels:
        piv = levels.get("pivots", {})
        out += [
            metric(k, piv.get(k), "support_resistance", "INR", symbol, piv.get("basis_date"))
            for k in ("pivot", "r1", "s1")
        ]
        for i, lvl in enumerate(levels.get("supports", [])[:2], 1):
            out.append(metric(f"support_{i}", lvl["price"], "support_resistance", "INR", symbol))
        for i, lvl in enumerate(levels.get("resistances", [])[:2], 1):
            out.append(metric(f"resistance_{i}", lvl["price"], "support_resistance", "INR", symbol))
    return compact(out)


async def run(inputs: dict[str, Any], deps: AgentDeps) -> Finding:
    entities = inputs["entities"]
    targets: list[str] = (entities.get("symbols") or [])[:MAX_SYMBOLS]
    if not targets and entities.get("index"):
        targets = [entities["index"]]
    if not targets:
        return Finding(agent=NAME, status="skipped", reason="no symbol or index to analyse")

    tools = await deps.toolbox.langchain_tools(TOOLS)
    agent = create_react_agent(
        deps.llm("specialist"),
        tools,
        prompt=load_prompt(NAME),
        response_format=TechnicalAnalysis,
    )
    evidence: dict[str, Any] = {}
    metrics: list[Metric] = []
    analyses: list[TechnicalAnalysis] = []
    for sym in targets:
        result = await agent.ainvoke(
            {
                "messages": [
                    HumanMessage(
                        f"Symbol: {sym}. Timeframe: {entities.get('timeframe', 'medium_term')}. "
                        f"User question: {inputs['query']}"
                    )
                ]
            },
            {"recursion_limit": 12},
        )
        for msg in result["messages"]:
            if isinstance(msg, ToolMessage):
                evidence[f"{msg.name}:{sym}"] = parse_tool_content(msg.content)
        # Guarantee the numbers we report come from tools, even if the LLM skipped a call.
        if (
            not isinstance(evidence.get(f"compute_indicators:{sym}"), dict)
            or "error" in evidence[f"compute_indicators:{sym}"]
        ):
            await call_tool(
                deps.toolbox,
                evidence,
                f"compute_indicators:{sym}",
                "compute_indicators",
                {"symbol": sym},
            )
        if f"support_resistance:{sym}" not in evidence:
            await call_tool(
                deps.toolbox,
                evidence,
                f"support_resistance:{sym}",
                "support_resistance",
                {"symbol": sym},
            )
        snap = evidence.get(f"compute_indicators:{sym}")
        if isinstance(snap, dict) and "error" not in snap:
            levels = evidence.get(f"support_resistance:{sym}")
            levels = levels if isinstance(levels, dict) and "error" not in levels else None
            metrics += indicator_metrics(snap.get("symbol", sym), snap, levels)
        analysis = TechnicalAnalysis.model_validate(result["structured_response"])
        analyses.append(analysis.model_copy(update={"symbol": sym}))

    if not metrics:
        return Finding(
            agent=NAME,
            status="failed",
            reason="indicator tools returned no data",
            evidence=evidence,
        )
    return Finding(
        agent=NAME,
        status="ok",
        output=TechnicalReport(analyses=analyses).model_dump(mode="json"),
        metrics=metrics,
        evidence=evidence,
        citations=[
            Citation(source="technicals-mcp", title="Computed from daily OHLCV", agent=NAME)
        ],
    )
