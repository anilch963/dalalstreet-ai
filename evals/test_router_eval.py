"""Router accuracy + agent-plan precision/recall over the labelled query set."""

import asyncio
import json
from pathlib import Path
from typing import Any

from conftest import record, requires_openai

from app.agents.base import AgentDeps
from app.agents.router import route
from app.graph.plans import PLANS
from app.llm import openai_llm
from app.schemas.common import Intent
from app.services.inprocess_toolbox import InProcessToolbox

ROWS = [json.loads(line) for line in (Path(__file__).parent / "datasets/router_golden.jsonl")
        .read_text(encoding="utf-8").splitlines() if line.strip()]


def plan_pr(pred: str, gold: str) -> tuple[float, float]:
    p, g = set(PLANS[Intent(pred)]), set(PLANS[Intent(gold)])
    inter = len(p & g)
    return (inter / len(p) if p else 1.0), (inter / len(g) if g else 1.0)


@requires_openai
async def test_router_accuracy_and_plan_quality(live_mcp_deps: Any) -> None:
    from mcp_servers.market_data.server import mcp as market

    deps = AgentDeps(toolbox=InProcessToolbox([market]), llm=openai_llm)
    sem = asyncio.Semaphore(8)

    async def one(row: dict[str, Any]) -> dict[str, Any]:
        async with sem:
            out = await route({"query": row["query"]}, deps)
        return {"row": row, "intent": out.intent.value, "entities": out.entities.model_dump()}

    preds = await asyncio.gather(*(one(r) for r in ROWS))
    intent_ok, sym_ok, sym_n, ent_ok, ent_n, precs, recs, errors = 0, 0, 0, 0, 0, [], [], []
    for p in preds:
        row, ent = p["row"], p["entities"]
        good_intent = p["intent"] == row["intent"]
        intent_ok += good_intent
        if row["symbols"]:
            sym_n += 1
            sym_ok += ent["symbols"] == row["symbols"]
        for key in ("sector", "index"):
            if key in row:
                ent_n += 1
                ent_ok += ent.get(key) == row[key]
        if row.get("expect_note"):
            ent_n += 1
            ent_ok += any("ambiguous" in n for n in ent["notes"])
        pr, rc = plan_pr(p["intent"], row["intent"])
        precs.append(pr)
        recs.append(rc)
        if not good_intent or (row["symbols"] and ent["symbols"] != row["symbols"]):
            errors.append({"query": row["query"], "expected": row["intent"], "got": p["intent"],
                           "symbols": ent["symbols"], "expected_symbols": row["symbols"]})
    metrics = {
        "router_n": len(ROWS),
        "router_intent_accuracy": intent_ok / len(ROWS),
        "router_symbol_accuracy": sym_ok / max(sym_n, 1),
        "router_entity_accuracy": ent_ok / max(ent_n, 1),
        "plan_precision": sum(precs) / len(precs),
        "plan_recall": sum(recs) / len(recs),
    }
    failures = record("router", metrics, {"errors": errors})
    assert not failures, failures
