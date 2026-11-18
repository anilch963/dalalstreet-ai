from app.agents.base import AgentDeps
from app.agents.router import route, router_node
from app.graph.state import RESET
from app.schemas.common import Intent
from app.schemas.router import RouterLLMOutput
from tests.agent_fakes import FakeLLM, FakeToolbox, market_handlers


def deps_for(llm_out: RouterLLMOutput | None) -> tuple[AgentDeps, FakeLLM, FakeToolbox]:
    llm = FakeLLM(structured={"RouterLLMOutput": llm_out} if llm_out else {})
    tb = FakeToolbox(market_handlers())
    return AgentDeps(toolbox=tb, llm=llm), llm, tb


async def test_resolves_company_and_sector() -> None:
    deps, _, tb = deps_for(RouterLLMOutput(intent=Intent.STOCK_DEEP_DIVE, company_mentions=["tcs"]))
    out = await route({"query": "Analyse TCS"}, deps)
    assert out.intent == Intent.STOCK_DEEP_DIVE
    assert out.entities.symbols == ["TCS"]
    assert out.entities.sector == "Information Technology"
    assert tb.called("symbol_lookup")[0]["query"] == "tcs"


async def test_ambiguous_hdfc_picks_hdfcbank_with_note() -> None:
    deps, _, _ = deps_for(RouterLLMOutput(intent=Intent.STOCK_TECHNICAL, company_mentions=["HDFC"]))
    out = await route({"query": "HDFC RSI?"}, deps)
    assert out.entities.symbols == ["HDFCBANK"]
    assert any("ambiguous" in n and "HDFCLIFE" in n for n in out.entities.notes)


async def test_follow_up_reuses_previous_symbols() -> None:
    deps, _, _ = deps_for(
        RouterLLMOutput(intent=Intent.STOCK_FUNDAMENTAL, uses_previous_context=True)
    )
    history = [
        {"query": "Analyse INFY", "intent": "stock_deep_dive", "entities": {"symbols": ["INFY"]}}
    ]
    out = await route({"query": "what about its valuation?", "history": history}, deps)
    assert out.entities.symbols == ["INFY"]
    assert any("Continuing with INFY" in n for n in out.entities.notes)


async def test_unresolved_company_downgrades_intent() -> None:
    deps, _, _ = deps_for(
        RouterLLMOutput(intent=Intent.STOCK_DEEP_DIVE, company_mentions=["Zzyzx Widgets"])
    )
    out = await route({"query": "Analyse Zzyzx Widgets"}, deps)
    assert out.intent == Intent.GENERAL
    assert out.entities.unresolved == ["Zzyzx Widgets"]


async def test_index_move_defaults_to_nifty_and_sector_alias() -> None:
    deps, _, _ = deps_for(RouterLLMOutput(intent=Intent.INDEX_MOVE))
    out = await route({"query": "Why did the market fall?"}, deps)
    assert out.entities.index == "NIFTY 50"
    deps, _, _ = deps_for(RouterLLMOutput(intent=Intent.SECTOR_ANALYSIS, sector="IT"))
    out = await route({"query": "How is IT doing?"}, deps)
    assert out.entities.sector == "Information Technology"


async def test_forced_intent_skips_llm_and_resets_state() -> None:
    deps, llm, _ = deps_for(None)  # any LLM call would raise
    update = await router_node(
        {"query": "Analyse TCS", "forced_intent": "stock_deep_dive", "forced_symbols": ["TCS"]},
        deps,
    )
    assert llm.structured_calls == []
    assert update["intent"] == "stock_deep_dive"
    assert update["entities"]["symbols"] == ["TCS"]
    assert update["findings"] == RESET and update["citations"] == [RESET]


def test_sector_matching_uses_whole_words() -> None:
    from app.agents.router import _match_sector

    assert _match_sector("IT") == "Information Technology"
    assert _match_sector("capital goods") == "Capital Goods"
    assert _match_sector("Financial Services") == "Financial Services"
    assert _match_sector("pharma") == "Healthcare"
    assert _match_sector("Space tourism") == "Space tourism"  # unknown kept verbatim
