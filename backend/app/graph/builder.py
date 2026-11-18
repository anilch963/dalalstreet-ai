"""Graph: START -> router -> supervisor -> (Send fan-out) specialists
-> [risk_scorer, stock intents] -> synthesizer -> guardrail -> (revise: synthesizer | END).

The router runs before the supervisor because the supervisor's plan is a function of
the router's intent. Specialists are registered in SPECIALISTS; anything the plan
table names that is not registered is skipped (recorded as a data gap).
"""

import logging
from collections.abc import Mapping
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send

from app.agents import (
    alert,
    fii_dii_flow,
    filings_rag,
    fundamental,
    geo_risk,
    global_macro,
    india_news,
    market_data,
    quarterly_results,
    risk_scorer,
    sector,
    sentiment,
    technical,
)
from app.agents.base import AgentDeps, AgentFn, run_safely
from app.agents.guardrail import after_guardrail, guardrail_node
from app.agents.router import router_node
from app.agents.supervisor import supervisor_node
from app.agents.synthesizer import synthesizer_node
from app.config import get_settings
from app.graph.plans import RISK_INTENTS
from app.graph.state import AgentInput, AnalysisState
from app.schemas.common import Intent

logger = logging.getLogger(__name__)


def default_specialists() -> dict[str, AgentFn]:
    return {
        "market_data": market_data.run,
        "technical": technical.run,
        "fundamental": fundamental.run,
        "quarterly_results": quarterly_results.run,
        "sector": sector.run,
        "india_news": india_news.run,
        "sentiment": sentiment.run,
        "fii_dii_flow": fii_dii_flow.run,
        "global_macro": global_macro.run,
        "geo_risk": geo_risk.run,
        "filings_rag": filings_rag.run,
        "alert": alert.run,
    }


def _specialist_node(name: str, fn: AgentFn, deps: AgentDeps) -> Any:
    async def node(inputs: AgentInput) -> dict[str, Any]:
        finding = await run_safely(name, fn, dict(inputs), deps)
        return {"findings": {name: finding.model_dump(mode="json")}}

    node.__name__ = name
    return node


def build_graph(
    deps: AgentDeps,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    specialists: Mapping[str, AgentFn] | None = None,
    with_risk: bool = True,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    specs = dict(default_specialists() if specialists is None else specialists)

    async def router(state: AnalysisState) -> dict[str, Any]:
        return await router_node(dict(state), deps)

    def supervisor(state: AnalysisState) -> dict[str, Any]:
        return supervisor_node(dict(state), specs.keys())

    async def synthesizer(state: AnalysisState, config: RunnableConfig) -> dict[str, Any]:
        return await synthesizer_node(dict(state), deps, config)

    async def risk(state: AnalysisState) -> dict[str, Any]:
        inputs = {
            "query": state.get("query", ""),
            "intent": state.get("intent", "general"),
            "entities": state.get("entities", {}),
            "findings": state.get("findings", {}),
        }
        finding = await run_safely("risk_scorer", risk_scorer.run, inputs, deps)
        return {"findings": {"risk_scorer": finding.model_dump(mode="json")}}

    settings = get_settings()

    def guardrail(state: AnalysisState) -> dict[str, Any]:
        return guardrail_node(
            dict(state), settings.guardrail_tolerance_pct, settings.guardrail_max_retries
        )

    def after_specialists(state: AnalysisState) -> str:
        intent = state.get("intent", "general")
        wants_risk = Intent(intent) in RISK_INTENTS and (state.get("entities") or {}).get("symbols")
        return "risk_scorer" if wants_risk and with_risk else "synthesizer"

    def dispatch(state: AnalysisState) -> list[Send] | str:
        payload = {
            "query": state.get("query", ""),
            "intent": state.get("intent", "general"),
            "entities": state.get("entities", {}),
            "findings": {},
            "user_id": state.get("user_id"),
        }
        sends = [Send(agent, payload) for agent in state.get("plan", []) if agent in specs]
        return sends or "synthesizer"

    g = StateGraph(AnalysisState)
    g.add_node("router", router)
    g.add_node("supervisor", supervisor)
    for name, fn in specs.items():
        g.add_node(name, _specialist_node(name, fn, deps))
        g.add_conditional_edges(name, after_specialists, ["risk_scorer", "synthesizer"])
    g.add_node("risk_scorer", risk)
    g.add_node("synthesizer", synthesizer)
    g.add_node("guardrail", guardrail)
    g.add_edge(START, "router")
    g.add_edge("router", "supervisor")
    g.add_conditional_edges("supervisor", dispatch, [*specs, "synthesizer"])
    g.add_edge("risk_scorer", "synthesizer")
    g.add_edge("synthesizer", "guardrail")
    g.add_conditional_edges("guardrail", after_guardrail, {"revise": "synthesizer", "end": END})
    return g.compile(checkpointer=checkpointer)


def node_names(graph: CompiledStateGraph[Any, Any, Any, Any]) -> set[str]:
    return {n for n in graph.nodes if not n.startswith("__")}
