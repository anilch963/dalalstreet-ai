"""Fuzzy symbol resolution over the Symbol table (stdlib difflib, no extra deps)."""

import re
from collections.abc import Sequence
from difflib import SequenceMatcher

from pydantic import BaseModel

from app.repositories.market import SymbolInfo

_SUFFIXES = re.compile(r"\b(ltd|limited|company|corporation|corp|inc|india|of)\b\.?", re.I)


class SymbolMatch(BaseModel):
    symbol: str
    name: str
    sector: str | None
    industry: str | None
    score: float  # 0..1
    match_type: str  # exact_symbol | symbol_prefix | name_contains | fuzzy


def _clean(name: str) -> str:
    return " ".join(_SUFFIXES.sub(" ", name.lower()).replace(".", " ").split())


def rank_symbols(query: str, symbols: Sequence[SymbolInfo], limit: int = 5) -> list[SymbolMatch]:
    q = query.strip()
    if not q:
        return []
    qu, ql = q.upper().removesuffix(".NS").removesuffix(".BO"), _clean(q)
    scored: list[SymbolMatch] = []
    for s in symbols:
        name = _clean(s.name)
        if s.symbol == qu:
            score, kind = 1.0, "exact_symbol"
        elif s.symbol.startswith(qu) and len(qu) >= 2:
            score, kind = 0.9 - 0.01 * (len(s.symbol) - len(qu)), "symbol_prefix"
        elif ql and (name.startswith(ql) or f" {ql}" in f" {name}"):
            score, kind = 0.85 if name.startswith(ql) else 0.8, "name_contains"
        else:
            score = (
                max(
                    SequenceMatcher(None, qu, s.symbol).ratio(),
                    SequenceMatcher(None, ql, name).ratio(),
                )
                * 0.75
            )
            kind = "fuzzy"
        if score >= 0.45:
            scored.append(
                SymbolMatch(
                    symbol=s.symbol,
                    name=s.name,
                    sector=s.sector,
                    industry=s.industry,
                    score=round(score, 3),
                    match_type=kind,
                )
            )
    scored.sort(key=lambda m: (-m.score, m.symbol))
    return scored[:limit]
