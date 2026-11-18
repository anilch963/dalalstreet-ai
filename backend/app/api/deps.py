from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from langgraph.graph.state import CompiledStateGraph

from app.auth.security import InvalidTokenError, decode_token
from app.repositories.users import UserRecord, UserStore
from app.services.toolbox import Toolbox

bearer = HTTPBearer(auto_error=False)


def get_graph(request: Request) -> CompiledStateGraph[Any, Any, Any, Any]:
    graph = getattr(request.app.state, "graph", None)
    if graph is None:
        raise HTTPException(503, "analysis graph not initialised")
    return graph  # type: ignore[no-any-return]


def get_toolbox(request: Request) -> Toolbox:
    toolbox = getattr(request.app.state, "toolbox", None)
    if toolbox is None:
        raise HTTPException(503, "MCP toolbox not initialised")
    return toolbox  # type: ignore[no-any-return]


def get_user_store(request: Request) -> UserStore:
    return request.app.state.user_store  # type: ignore[no-any-return]


async def optional_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> UserRecord | None:
    if creds is None:
        return None
    try:
        user_id = decode_token(creds.credentials)
    except InvalidTokenError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or expired token") from exc
    user = await get_user_store(request).get_user(user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "user not found")
    return user


async def current_user(user: UserRecord | None = Depends(optional_user)) -> UserRecord:
    if user is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "login required", headers={"WWW-Authenticate": "Bearer"}
        )
    return user


def rate_limit(bucket: str, limit_attr: str) -> Callable[..., Awaitable[None]]:
    """Per-user limit (per-IP when anonymous); limit comes from settings.<limit_attr>."""

    async def dep(request: Request, user: UserRecord | None = Depends(optional_user)) -> None:
        limiter = getattr(request.app.state, "rate_limiter", None)
        if limiter is None:
            return
        limit = getattr(request.app.state.settings, limit_attr)
        ident = f"u:{user.id}" if user else f"ip:{request.client.host if request.client else '?'}"
        allowed, retry = await limiter.hit(bucket, ident, limit)
        if not allowed:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                f"rate limit: {limit}/min for {bucket}",
                headers={"Retry-After": str(retry)},
            )

    return dep
