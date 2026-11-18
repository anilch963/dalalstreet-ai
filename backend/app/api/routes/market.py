"""Dashboard data endpoints (JSON). All data flows through MCP tools."""

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import get_toolbox
from app.core.market_calendar import is_market_open, now_ist
from app.services.toolbox import Toolbox, ToolCallError

router = APIRouter(prefix="/api/v1", tags=["market"])


async def _safe(toolbox: Toolbox, name: str, args: dict[str, Any], errors: dict[str, str]) -> Any:
    try:
        return await toolbox.call(name, args)
    except ToolCallError as exc:
        errors[name if name not in errors else f"{name}:{args}"] = str(exc)
        return None


@router.get("/market/overview")
async def market_overview(toolbox: Toolbox = Depends(get_toolbox)) -> dict[str, Any]:
    """Indices, global cues, NIFTY 50 breadth/sectors and FII/DII trend in one call.
    Partial failures are reported in `errors` instead of failing the whole response."""
    errors: dict[str, str] = {}
    indices_names = ["NIFTY 50", "SENSEX", "BANK NIFTY"]
    results = await asyncio.gather(
        *(_safe(toolbox, "get_index", {"name": n}, errors) for n in indices_names),
        _safe(toolbox, "get_global_indices", {}, errors),
        _safe(toolbox, "get_market_breadth", {"index": "NIFTY 50"}, errors),
        _safe(toolbox, "sector_performance", {"index": "NIFTY 50"}, errors),
        _safe(toolbox, "fii_dii_trend", {"days": 10}, errors),
    )
    indices = [r for r in results[:3] if r]
    global_q, breadth, sectors, flows = results[3:]
    return {
        "time_ist": now_ist().isoformat(timespec="seconds"),
        "market_open": is_market_open(),
        "indices": indices,
        "global": global_q or [],
        "breadth": breadth,
        "sectors": (sectors or {}).get("sectors", []),
        "flows": flows,
        "errors": errors,
    }


@router.get("/flows/fii-dii")
async def flows(
    days: int = Query(30, ge=1, le=250), toolbox: Toolbox = Depends(get_toolbox)
) -> dict[str, Any]:
    errors: dict[str, str] = {}
    daily, trend = await asyncio.gather(
        _safe(toolbox, "get_fii_dii", {"days": days}, errors),
        _safe(toolbox, "fii_dii_trend", {"days": max(5, days)}, errors),
    )
    if daily is None and trend is None:
        raise HTTPException(502, "; ".join(errors.values()))
    return {"daily": daily, "trend": trend, "errors": errors}


@router.get("/results/calendar")
async def results_calendar(
    days_ahead: int = Query(30, ge=0, le=180),
    days_back: int = Query(7, ge=0, le=90),
    symbol: str | None = Query(None, max_length=32),
    toolbox: Toolbox = Depends(get_toolbox),
) -> Any:
    args: dict[str, Any] = {"days_ahead": days_ahead, "days_back": days_back}
    if symbol:
        args["symbol"] = symbol
    try:
        return await toolbox.call("results_calendar", args)
    except ToolCallError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/sectors/heatmap")
async def sectors_heatmap(
    index: str = Query("NIFTY 50", max_length=30), toolbox: Toolbox = Depends(get_toolbox)
) -> Any:
    try:
        return await toolbox.call("sector_performance", {"index": index})
    except ToolCallError as exc:
        raise HTTPException(502, str(exc)) from exc
