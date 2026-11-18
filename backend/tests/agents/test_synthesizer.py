from app.agents.base import AgentDeps
from app.agents.synthesizer import assemble, brief, synthesize
from app.schemas.common import DISCLAIMER
from tests.agent_fakes import FakeLLM, FakeToolbox

STATE = {
    "query": "Analyse TCS",
    "intent": "stock_deep_dive",
    "entities": {"symbols": ["TCS"], "notes": ["note A"]},
    "findings": {
        "market_data": {
            "agent": "market_data",
            "status": "ok",
            "output": {"summary": "TCS rose 1%.", "price_action": "up"},
            "metrics": [
                {
                    "name": "price",
                    "value": 4100.5,
                    "unit": "INR",
                    "symbol": "TCS",
                    "source": "get_quote",
                }
            ],
            "evidence": {"quote:TCS": {"price": 4100.5}},
            "citations": [{"source": "yfinance", "title": "Market data"}],
        },
        "fundamental": {"agent": "fundamental", "status": "skipped", "reason": "n/a"},
        "technical": {"agent": "technical", "status": "failed", "reason": "timed out"},
    },
}


def test_brief_hides_raw_evidence_and_lists_gaps() -> None:
    b = brief(STATE)
    assert "evidence" not in b["findings"]["market_data"]
    assert {g["agent"] for g in b["data_gaps"]} == {"fundamental", "technical"}


def test_assemble_appends_disclaimer_exactly_once() -> None:
    narrative = "## Summary\nTCS closed at 4100.5.\n\n*For educational purposes only. Not advice.*"
    r = assemble(STATE, narrative)
    assert r.markdown.count("For educational purposes only") == 1
    assert r.markdown.rstrip().endswith(f"*{DISCLAIMER}*")
    assert r.title == "TCS — Stock deep dive"
    assert [s.agent for s in r.sections] == ["market_data"]
    assert r.key_metrics[0].value == 4100.5
    assert {g.agent for g in r.data_gaps} == {"fundamental", "technical"}
    assert r.notes == ["note A"] and r.citations[0].source == "yfinance"


async def test_synthesize_streams_narrative_with_corrections_in_prompt() -> None:
    llm = FakeLLM(text="## Summary\nFixed draft.")
    state = {**STATE, "corrections": ["Remove the number 999."]}
    r = await synthesize(state, AgentDeps(toolbox=FakeToolbox({}), llm=llm))
    assert r.markdown.startswith("## Summary\nFixed draft.")
