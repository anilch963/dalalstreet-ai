"""Watchlist + cached daily AI digests."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.deps import current_user, get_toolbox, get_user_store
from app.providers.base import normalize_symbol
from app.repositories.users import UserRecord, UserStore
from app.schemas.digest import Digest
from app.services.toolbox import Toolbox, ToolCallError

router = APIRouter(prefix="/api/v1/watchlist", tags=["watchlist"])
DIGEST_NOTE = "Digests are generated after 16:30 IST on trading days."


class AddItem(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)


class WatchItem(BaseModel):
    symbol: str
    digest: Digest | None


class WatchlistOut(BaseModel):
    items: list[WatchItem]
    note: str = DIGEST_NOTE


async def _digests(request: Request, symbols: list[str]) -> WatchlistOut:
    cache = getattr(request.app.state, "digest_cache", None)
    items = [WatchItem(symbol=s, digest=await cache.get(s) if cache else None) for s in symbols]
    return WatchlistOut(items=items)


@router.get("", response_model=WatchlistOut)
async def get_watchlist(
    request: Request,
    user: UserRecord = Depends(current_user),
    store: UserStore = Depends(get_user_store),
) -> WatchlistOut:
    return await _digests(request, await store.watchlist(user.id))


@router.post("/items", response_model=WatchlistOut, status_code=201)
async def add_item(
    body: AddItem,
    request: Request,
    user: UserRecord = Depends(current_user),
    store: UserStore = Depends(get_user_store),
    toolbox: Toolbox = Depends(get_toolbox),
) -> WatchlistOut:
    symbol = normalize_symbol(body.symbol)
    try:
        matches: list[dict[str, Any]] = await toolbox.call("symbol_lookup", {"query": symbol})
    except ToolCallError as exc:
        raise HTTPException(502, str(exc)) from exc
    if not matches or matches[0]["symbol"] != symbol:
        raise HTTPException(404, f"unknown NSE symbol {symbol!r}")
    await store.add_to_watchlist(user.id, symbol)
    return await _digests(request, await store.watchlist(user.id))


@router.delete("/items/{symbol}", response_model=WatchlistOut)
async def remove_item(
    symbol: str,
    request: Request,
    user: UserRecord = Depends(current_user),
    store: UserStore = Depends(get_user_store),
) -> WatchlistOut:
    if not await store.remove_from_watchlist(user.id, normalize_symbol(symbol)):
        raise HTTPException(404, "symbol not in watchlist")
    return await _digests(request, await store.watchlist(user.id))
