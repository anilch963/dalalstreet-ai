from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from app.agents.guardrail import (
    advice_phrases,
    check,
    extract_numbers,
    guardrail_node,
    release,
    strip_advice,
)
from app.schemas.common import DISCLAIMER

FINDINGS: dict[str, Any] = {
    "market_data": {
        "status": "ok",
        "evidence": {"quote:TCS": {"price": 2388.8999, "change_pct": -0.73}},
        "metrics": [{"name": "return_1y", "value": -21.6}],
    },
    "filings_rag": {
        "status": "ok",
        "evidence": {"search": {"hits": [{"content": "TCV of US$9.6 billion for the quarter"}]}},
    },
}


def report(md: str, sections: list[str] | None = None, cited: list[str] | None = None) -> dict:
    return {
        "markdown": f"{md}\n\n---\n*{DISCLAIMER}*",
        "sections": [{"agent": a} for a in (sections or ["market_data"])],
        "citations": [{"agent": a, "source": "x"} for a in (cited or ["market_data"])],
    }


def test_extract_numbers_ignores_identifiers_dates_counts_and_citations() -> None:
    nums = extract_numbers(
        "EMA200 and RSI14 in Q2 FY27 on 2026-11-18 (Nov 18, 2026), over 5 days and 52-week. "
        "Price ₹2,388.90, change -0.73%, TCV $9.6 billion [Doc, p. 4]. 18 advances."
    )
    assert [(v, d) for _, v, d in nums] == [(2388.9, 2), (-0.73, 2), (9.6, 1)]


def test_numbers_verified_with_tolerance_rounding_and_sign() -> None:
    ok = check(
        report("TCS at ₹2,388.90 (₹2,389), fell 0.73%, 1y -21.6%, TCV $9.6 billion."), FINDINGS, 0.5
    )
    assert ok.passed and ok.numbers_checked == 5 and ok.unverified == []
    bad = check(report("TCS at ₹2,500, up 12.4%."), FINDINGS, 0.5)
    assert not bad.passed and bad.unverified == ["₹2,500", "12.4"]
    assert any("Unverified figures" in c for c in bad.corrections)


def test_advice_language_is_blocked_but_flow_vocabulary_is_not() -> None:
    assert (
        advice_phrases("FIIs were net sellers; a sell-off hit banks. Selling pressure eased.") == []
    )
    found = advice_phrases("Investors should buy on dips. Target price ₹3000. Returns guaranteed.")
    assert {"should buy", "Target price", "guaranteed"} <= set(found)
    assert (
        strip_advice("Good results. You should accumulate. Margins rose.")
        == "Good results. Margins rose."
    )


def test_citation_coverage_and_disclaimer() -> None:
    r = check(
        report("No numbers.", sections=["market_data", "filings_rag", "sentiment"]), FINDINGS, 0.5
    )
    assert r.citation_coverage == 0.5 and r.uncited_sections == ["filings_rag"]
    assert not r.passed  # filings content without citations fails
    no_disc = check({"markdown": "Text only.", "sections": [], "citations": []}, FINDINGS, 0.5)
    assert not no_disc.disclaimer_present and not no_disc.passed


def test_node_loops_then_releases_sanitised_after_max_retries() -> None:
    state = {"report": report("Up 99.9%. You should buy now."), "findings": FINDINGS, "revision": 0}
    first = guardrail_node(state, 0.5, max_retries=2)
    assert first["revision"] == 1 and first["corrections"] and not first["guardrail"]["final"]
    last = guardrail_node({**state, "revision": 2}, 0.5, max_retries=2)
    g, md = last["guardrail"], last["report"]["markdown"]
    assert g["final"] and not g["passed"]
    assert "should buy" not in md and "Fact-check" in md and "99.9" in md.split("Fact-check")[1]
    assert md.rstrip().endswith(f"*{DISCLAIMER}*") and last["history"]


def test_release_attaches_summary() -> None:
    r = check(report("Price ₹2,388.90."), FINDINGS, 0.5)
    out = release(report("Price ₹2,388.90."), r)
    assert out["guardrail"]["numeric_accuracy"] == 1.0 and out["guardrail"]["passed"]


async def test_graph_rewrites_after_failed_fact_check() -> None:
    from app.graph.builder import build_graph
    from tests.agent_fakes import FakeLLM
    from tests.test_graph import make_deps

    deps, base, _ = make_deps()

    class DraftsLLM(FakeLLM):
        """Serves a different synthesizer draft on each reasoning call."""

        def __init__(self, drafts: list[str]) -> None:
            super().__init__(structured=base.structured, script=base.script)
            self.drafts = iter(drafts)

        def __call__(self, role: str, *, streaming: bool = False) -> Any:
            if role == "reasoning":
                self.text = next(self.drafts)
            return super().__call__(role, streaming=streaming)

    deps.llm = DraftsLLM(
        [
            "## Summary\nTCS will hit ₹9,999. You should buy.",
            "## Summary\nTCS is in an uptrend.",
        ]
    )
    graph = build_graph(deps, InMemorySaver())
    out = await graph.ainvoke({"query": "Analyse TCS"}, {"configurable": {"thread_id": "g1"}})
    rep = out["report"]
    assert rep["revision"] == 1 and rep["guardrail"]["passed"] is True
    assert "9,999" not in rep["markdown"] and "should buy" not in rep["markdown"]
