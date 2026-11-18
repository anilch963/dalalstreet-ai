"""End-to-end report evals: full graph, live data, live LLM, fact-check and compliance."""

import asyncio
import time
from pathlib import Path
from typing import Any

import yaml
from conftest import record, requires_openai
from langchain_core.callbacks import UsageMetadataCallbackHandler
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.base import AgentDeps
from app.agents.guardrail import advice_phrases
from app.config import get_settings
from app.graph.builder import build_graph
from app.llm import openai_llm
from app.observability import usage_summary
from app.schemas.common import DISCLAIMER
from app.services.inprocess_toolbox import InProcessToolbox, all_servers

CASES = yaml.safe_load(
    (Path(__file__).parent / "datasets/reports_golden.yaml").read_text(encoding="utf-8")
)["reports"]
LOCAL_FILINGS = Path(get_settings().filings_dir) / "index" / "local_index.json"


@requires_openai
async def test_end_to_end_reports(live_mcp_deps: Any) -> None:
    from app.rag.semantic_cache import NullCache

    live_mcp_deps.override(answer_cache=NullCache())
    s = get_settings()
    deps = AgentDeps(toolbox=InProcessToolbox(all_servers()), llm=openai_llm,
                     agent_timeout_s=s.agent_timeout_s)
    graph = build_graph(deps, InMemorySaver())
    # Warm-up (untimed): in production the 16:00 IST ingest job keeps NIFTY 50 closes in
    # Postgres and Redis holds hot quotes. Evals run without both, so pre-load constituent
    # prices once (as the EOD table would) and warm the indicator code, then time reports.
    t_warm = time.perf_counter()
    await deps.toolbox.call("sector_performance", {"index": "NIFTY 50"})
    await deps.toolbox.call("compute_indicators", {"symbol": "NIFTY 50"})
    warmup_s = round(time.perf_counter() - t_warm, 1)
    # 2 concurrent reports: evals run with cold caches (no Redis/DB), and 3 parallel deep
    # dives exceed Yahoo Finance's unauthenticated rate limit from a single machine.
    sem = asyncio.Semaphore(2)

    async def one(i: int, case: dict[str, Any]) -> dict[str, Any]:
        usage = UsageMetadataCallbackHandler()
        async with sem:
            t0 = time.perf_counter()
            try:
                out = await graph.ainvoke(
                    {"query": case["query"]},
                    {"configurable": {"thread_id": f"eval-{i}"}, "callbacks": [usage],
                     "recursion_limit": 60},
                )
                err = None
            except Exception as exc:  # noqa: BLE001 - recorded as a failed case
                out, err = {}, repr(exc)
            secs = time.perf_counter() - t0
        return {"case": case, "out": out, "error": err, "secs": secs,
                "cost": usage_summary(usage)["cost_usd_estimate"]}

    runs = await asyncio.gather(*(one(i, c) for i, c in enumerate(CASES)))
    ok = intent_ok = agents_ok = agents_n = compliant = first_pass = 0
    accuracies: list[float] = []
    rows = []
    for r in runs:
        case, out = r["case"], r["out"]
        rep = out.get("report") or {}
        g = rep.get("guardrail") or {}
        findings = out.get("findings") or {}
        produced = bool(rep.get("markdown"))
        ok += produced
        intent_ok += out.get("intent") == case["intent"]
        required = [a for a in case["agents_ok"]
                    if not (a == "filings_rag" and not LOCAL_FILINGS.exists())]
        good = [a for a in required if (findings.get(a) or {}).get("status") == "ok"]
        agents_n += len(required)
        agents_ok += len(good)
        md = rep.get("markdown", "")
        is_compliant = produced and not advice_phrases(md) and DISCLAIMER in md
        compliant += is_compliant
        if g:
            accuracies.append(float(g.get("numeric_accuracy", 0.0)))
            first_pass += rep.get("revision", 0) == 0 and g.get("passed", False)
        rows.append({
            "query": case["query"], "intent": out.get("intent"), "expected": case["intent"],
            "secs": round(r["secs"], 1), "cost_usd": r["cost"], "revision": rep.get("revision"),
            "numbers": f"{g.get('numbers_verified')}/{g.get('numbers_checked')}",
            "unverified": g.get("unverified"), "missing_agents": sorted(set(required) - set(good)),
            "compliant": is_compliant, "error": r["error"],
            "failed_reasons": {a: (findings.get(a) or {}).get("reason")
                               for a in sorted(set(required) - set(good))},
        })
    n = len(CASES)
    metrics = {
        "report_n": n,
        "report_success_rate": ok / n,
        "report_intent_accuracy": intent_ok / n,
        "report_required_agents_ok": agents_ok / max(agents_n, 1),
        "report_numeric_accuracy": sum(accuracies) / max(len(accuracies), 1),
        "report_first_draft_pass_rate": first_pass / n,
        "report_compliance": compliant / n,
        "report_mean_latency_s": round(sum(r["secs"] for r in runs) / n, 1),
        "report_total_cost_usd": round(sum(r["cost"] for r in runs), 4),
        "report_warmup_s": warmup_s,
    }
    failures = record("reports", metrics, {"cases": rows})
    assert not failures, failures
