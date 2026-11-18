"""Regional & Geopolitical Risk agent: YAML exposure map + live global headlines."""

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.agents.base import AgentDeps, call_tool, headline_from, interpret, numbered_headlines
from app.schemas.common import Citation, Finding
from app.schemas.geo_risk import GeoRiskAssessment, GeoRiskLLM, RegionRisk
from app.schemas.india_news import Headline

NAME = "geo_risk"
MAP_FILE = Path(__file__).resolve().parent.parent / "data" / "geo_exposure.yaml"
MAX_REGIONS = 4


@lru_cache
def exposure_map() -> dict[str, dict[str, Any]]:
    data: dict[str, dict[str, Any]] = yaml.safe_load(MAP_FILE.read_text(encoding="utf-8"))[
        "regions"
    ]
    return data


def relevant_regions(entities: dict[str, Any]) -> list[str]:
    """Regions whose exposures touch the entities' sector/symbols; top regions if market-wide."""
    sector, symbols = entities.get("sector"), set(entities.get("symbols") or [])
    if not sector and not symbols:
        return list(exposure_map())[:MAX_REGIONS]
    hits = [
        key
        for key, region in exposure_map().items()
        if any(
            e.get("sector") == sector or symbols & set(e.get("symbols", []))
            for e in region["exposures"]
        )
    ]
    return hits[:MAX_REGIONS]


async def run(inputs: dict[str, Any], deps: AgentDeps) -> Finding:
    regions = relevant_regions(inputs["entities"])
    if not regions:
        empty = GeoRiskAssessment(
            risks=[],
            overall_level="low",
            summary="No mapped geopolitical exposures for this subject.",
        )
        return Finding(agent=NAME, status="ok", output=empty.model_dump(mode="json"))
    emap = exposure_map()
    evidence: dict[str, Any] = {}
    items: list[dict[str, Any]] = []
    region_of: list[str] = []
    for key in regions:
        res = await call_tool(
            deps.toolbox,
            evidence,
            f"geo_news:{key}",
            "search_global_news",
            {"query": emap[key]["query"], "days": 7, "limit": 5},
        )
        for it in (res or {}).get("items", []):
            items.append(it)
            region_of.append(key)
    if not items and evidence and all("error" in v for v in evidence.values()):
        return Finding(
            agent=NAME, status="failed", reason="global news unavailable", evidence=evidence
        )
    context = {
        "exposure_map": {
            k: {kk: emap[k][kk] for kk in ("label", "channels", "exposures")} for k in regions
        },
        "headlines": [{**h, "region": region_of[h["index"]]} for h in numbered_headlines(items)],
    }
    llm = await interpret(deps, NAME, GeoRiskLLM, inputs["query"], context, 16000)
    risks: list[RegionRisk] = []
    for r in llm.risks:
        if r.region not in emap:
            continue  # only regions from the curated map are reported
        exposures = emap[r.region]["exposures"]
        heads = [
            Headline.model_validate(headline_from(items[i]))
            for i in r.headline_indices
            if 0 <= i < len(items)
        ]
        risks.append(
            RegionRisk(
                region=r.region,
                label=emap[r.region]["label"],
                affected_sectors=sorted({e["sector"] for e in exposures}),
                affected_symbols=sorted({s for e in exposures for s in e.get("symbols", [])}),
                impact=r.impact,
                severity=r.severity,
                explanation=r.explanation,
                headlines=heads,
            )
        )
    out = GeoRiskAssessment(risks=risks, overall_level=llm.overall_level, summary=llm.summary)
    cites = [
        Citation(source=h.source, title=h.title, url=h.url, agent=NAME)
        for r in risks
        for h in r.headlines
    ]
    return Finding(
        agent=NAME,
        status="ok",
        output=out.model_dump(mode="json"),
        evidence=evidence,
        citations=cites,
    )
