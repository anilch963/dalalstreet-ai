"""Intent & Entity Router: intent classification + symbol / sector / index resolution."""

import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.base import AgentDeps, load_prompt
from app.graph.state import RESET
from app.providers.base import normalize_index
from app.schemas.common import STOCK_INTENTS, Entities, Intent
from app.schemas.router import RouterLLMOutput, RouterOutput
from app.services.toolbox import Toolbox, ToolCallError

logger = logging.getLogger(__name__)

# When a mention matches several symbols equally well, prefer the flagship listing.
PREFERRED: dict[str, str] = {
    "HDFC": "HDFCBANK",
    "ICICI": "ICICIBANK",
    "KOTAK": "KOTAKBANK",
    "SBI": "SBIN",
    "BAJAJ": "BAJFINANCE",
    "ADANI": "ADANIENT",
    "MAHINDRA": "M&M",
    "AIRTEL": "BHARTIARTL",
    "TATA MOTORS": "TMPV",
}
AMBIGUITY_MARGIN = 0.03
MAX_SYMBOLS = 3


@lru_cache
def known_sectors() -> list[str]:
    data = Path(__file__).resolve().parent.parent / "data" / "nifty50.json"
    return sorted(
        {c["sector"] for c in json.loads(data.read_text(encoding="utf-8"))["constituents"]}
    )


def _match_sector(raw: str | None) -> str | None:
    if not raw:
        return None
    low = " ".join(raw.lower().split())
    aliases = {
        "it": "Information Technology",
        "tech": "Information Technology",
        "bank": "Financial Services",
        "banks": "Financial Services",
        "banking": "Financial Services",
        "pharma": "Healthcare",
        "auto": "Automobile and Auto Components",
        "autos": "Automobile and Auto Components",
        "fmcg": "Fast Moving Consumer Goods",
        "metal": "Metals & Mining",
        "metals": "Metals & Mining",
        "energy": "Oil Gas & Consumable Fuels",
        "oil": "Oil Gas & Consumable Fuels",
    }
    if low in aliases:
        return aliases[low]
    # Whole-word containment only ("it" must not match "Capital Goods").
    words = set(re.findall(r"[a-z&]+", low))
    for s in known_sectors():
        if s.lower() == low or (words and words <= set(re.findall(r"[a-z&]+", s.lower()))):
            return s
    return raw.strip()


async def resolve_mention(
    mention: str, toolbox: Toolbox
) -> tuple[str | None, str | None, str | None]:
    """Returns (symbol, sector, note)."""
    try:
        matches: list[dict[str, Any]] = await toolbox.call(
            "symbol_lookup", {"query": mention, "limit": 5}
        )
    except ToolCallError as exc:
        logger.warning("symbol_lookup failed", extra={"mention": mention, "error": str(exc)})
        return None, None, None
    if not matches:
        return None, None, None
    top = matches[0]
    rivals = [
        m
        for m in matches[1:]
        if top["match_type"] != "exact_symbol" and m["score"] >= top["score"] - AMBIGUITY_MARGIN
    ]
    if not rivals:
        return top["symbol"], top.get("sector"), None
    candidates = [top, *rivals]
    preferred = PREFERRED.get(mention.strip().upper())
    chosen = next((m for m in candidates if m["symbol"] == preferred), top)
    others = ", ".join(m["symbol"] for m in candidates if m is not chosen)
    note = (
        f"'{mention}' is ambiguous: assumed {chosen['symbol']} ({chosen['name']}); "
        f"also matches {others}. Name the company explicitly if you meant another."
    )
    return chosen["symbol"], chosen.get("sector"), note


async def classify(query: str, history: list[dict[str, Any]], deps: AgentDeps) -> RouterLLMOutput:
    system = load_prompt("router").replace("{SECTORS}", ", ".join(known_sectors()))
    context = ""
    if history:
        last = history[-1]
        context = (
            f"\n\nPrevious question: {last.get('query')!r} "
            f"(intent={last.get('intent')}, symbols={last.get('entities', {}).get('symbols')})"
        )
    llm = deps.llm("specialist").with_structured_output(RouterLLMOutput)
    result = await llm.ainvoke(
        [SystemMessage(system), HumanMessage(f"User message: {query}{context}")]
    )
    return RouterLLMOutput.model_validate(result)


async def route(state: dict[str, Any], deps: AgentDeps) -> RouterOutput:
    history = state.get("history") or []
    forced_intent = state.get("forced_intent")
    if forced_intent:
        raw = RouterLLMOutput(
            intent=Intent(forced_intent),
            company_mentions=list(state.get("forced_symbols") or []),
            sector=state.get("forced_sector"),
            index=state.get("forced_index"),
        )
    else:
        raw = await classify(state["query"], history, deps)

    entities = Entities(timeframe=raw.timeframe)
    sector_from_symbol: str | None = None
    for mention in raw.company_mentions:
        symbol, sector, note = await resolve_mention(mention, deps.toolbox)
        if symbol is None:
            entities.unresolved.append(mention)
            continue
        if symbol not in entities.symbols:
            entities.symbols.append(symbol)
        sector_from_symbol = sector_from_symbol or sector
        if note:
            entities.notes.append(note)
    if len(entities.symbols) > MAX_SYMBOLS:
        entities.notes.append(
            f"Analysing the first {MAX_SYMBOLS} companies only: {', '.join(entities.symbols[:3])}."
        )
        entities.symbols = entities.symbols[:MAX_SYMBOLS]

    intent = raw.intent
    prev_symbols = (history[-1].get("entities", {}).get("symbols") if history else None) or []
    if (
        not entities.symbols
        and intent in STOCK_INTENTS
        and prev_symbols
        and (raw.uses_previous_context or not raw.company_mentions)
    ):
        entities.symbols = list(prev_symbols)
        entities.notes.append(f"Continuing with {', '.join(prev_symbols)} from your last question.")

    entities.sector = _match_sector(raw.sector) or sector_from_symbol
    if raw.index:
        try:
            code = normalize_index(raw.index)
            entities.index = {"NIFTY50": "NIFTY 50", "BANKNIFTY": "BANK NIFTY"}.get(code, code)
        except ValueError:
            entities.notes.append(f"Unknown index '{raw.index}'.")
    if intent == Intent.INDEX_MOVE and not entities.index:
        entities.index = "NIFTY 50"

    if intent in STOCK_INTENTS and not entities.symbols:
        detail = f" ({', '.join(entities.unresolved)})" if entities.unresolved else ""
        entities.notes.append(
            f"Could not identify an NSE-listed company{detail}; answering generally."
        )
        intent = Intent.SECTOR_ANALYSIS if entities.sector else Intent.GENERAL
    return RouterOutput(intent=intent, entities=entities)


async def router_node(state: dict[str, Any], deps: AgentDeps) -> dict[str, Any]:
    out = await route(state, deps)
    logger.info(
        "routed",
        extra={"intent": out.intent.value, "symbols": out.entities.symbols},
    )
    return {
        "intent": out.intent.value,
        "entities": out.entities.model_dump(),
        "findings": RESET,
        "citations": [RESET],
        "report": None,
        "guardrail": None,
        "revision": 0,
        "corrections": [],
    }
