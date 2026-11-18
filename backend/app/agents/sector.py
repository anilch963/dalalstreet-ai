"""Sector Analysis agent: sector vs market performance, leaders and laggards."""

from typing import Any

from app.agents.base import AgentDeps, call_tool, compact, interpret, metric
from app.schemas.common import Citation, Finding, Metric
from app.schemas.sector import SectorAnalysis

NAME = "sector"
PERIODS = ("1d", "1w", "1m")


def pick_sector(sectors: list[dict[str, Any]], wanted: str | None) -> dict[str, Any] | None:
    if not wanted:
        return None
    w = wanted.lower()
    exact = next((s for s in sectors if s["sector"].lower() == w), None)
    return exact or next(
        (s for s in sectors if w in s["sector"].lower() or s["sector"].lower() in w), None
    )


async def run(inputs: dict[str, Any], deps: AgentDeps) -> Finding:
    ent = inputs["entities"]
    evidence: dict[str, Any] = {}
    perf = await call_tool(
        deps.toolbox, evidence, "sector_performance", "sector_performance", {"index": "NIFTY 50"}
    )
    if not perf or not perf.get("sectors"):
        return Finding(
            agent=NAME, status="failed", reason="sector performance unavailable", evidence=evidence
        )
    as_of = perf.get("as_of")
    metrics: list[Metric | None] = [
        metric(
            f"nifty50_equal_weight_avg_change_{p}",
            perf.get(f"index_avg_change_{p}_pct"),
            "sector_performance",
            "%",
            None,
            as_of,
        )
        for p in PERIODS
    ]
    target = pick_sector(perf["sectors"], ent.get("sector"))
    focus: dict[str, Any] = {
        "index": perf["index"],
        "as_of": as_of,
        "index_avg_change_pct": {p: perf.get(f"index_avg_change_{p}_pct") for p in PERIODS},
    }
    if target:
        focus["sector"] = target
        metrics += [
            metric(
                f"sector_avg_change_{p}",
                target.get(f"avg_change_{p}_pct"),
                "sector_performance",
                "%",
                target["sector"],
                as_of,
            )
            for p in PERIODS
        ]
        for m in target["members"]:
            if m["symbol"] in (ent.get("symbols") or []):
                metrics += [
                    metric(
                        f"stock_change_{p}",
                        m.get(f"change_{p}_pct"),
                        "sector_performance",
                        "%",
                        m["symbol"],
                        as_of,
                    )
                    for p in PERIODS
                ]
    else:
        keys = (
            "sector",
            "avg_change_1d_pct",
            "avg_change_1w_pct",
            "avg_change_1m_pct",
            "advances_1d",
            "declines_1d",
        )
        focus["sectors"] = [{k: s[k] for k in keys} for s in perf["sectors"]]
        for s in perf["sectors"]:
            metrics.append(
                metric(
                    "sector_avg_change_1d",
                    s.get("avg_change_1d_pct"),
                    "sector_performance",
                    "%",
                    s["sector"],
                    as_of,
                )
            )
    analysis = await interpret(deps, NAME, SectorAnalysis, inputs["query"], focus, 14000)
    if target and not analysis.sector:
        analysis.sector = target["sector"]
    return Finding(
        agent=NAME,
        status="ok",
        output=analysis.model_dump(mode="json"),
        metrics=compact(metrics),
        evidence=evidence,
        citations=[
            Citation(source="market-data-mcp", title="NIFTY 50 sector performance", agent=NAME)
        ],
    )
