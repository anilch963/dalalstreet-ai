"""Read-only market data for the UI, served through the MCP toolbox (one data path)."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import get_toolbox
from app.providers.base import normalize_symbol
from app.services.toolbox import Toolbox, ToolCallError

router = APIRouter(prefix="/api/v1", tags=["stocks"])


async def _call(toolbox: Toolbox, name: str, args: dict[str, Any]) -> Any:
    try:
        return await toolbox.call(name, args)
    except ToolCallError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/stocks/{symbol}/ohlcv")
async def ohlcv(
    symbol: str,
    days: int = Query(365, ge=5, le=3650),
    toolbox: Toolbox = Depends(get_toolbox),
) -> Any:
    return await _call(toolbox, "get_ohlcv", {"symbol": normalize_symbol(symbol), "days": days})


@router.get("/stocks/{symbol}/quote")
async def quote(symbol: str, toolbox: Toolbox = Depends(get_toolbox)) -> Any:
    return await _call(toolbox, "get_quote", {"symbol": normalize_symbol(symbol)})


@router.get("/symbols/search")
async def search_symbols(
    q: str = Query(min_length=1, max_length=50),
    limit: int = Query(8, ge=1, le=20),
    toolbox: Toolbox = Depends(get_toolbox),
) -> Any:
    return await _call(toolbox, "symbol_lookup", {"query": q, "limit": limit})
