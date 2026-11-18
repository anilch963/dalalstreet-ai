"""Alerts: natural-language creation (Alert agent), list, delete, WebSocket stream."""

import asyncio
import logging
from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from pydantic import BaseModel, Field

from app.agents import alert as alert_agent
from app.api.deps import current_user, get_toolbox, rate_limit
from app.auth.security import InvalidTokenError, decode_token
from app.repositories.users import UserRecord
from app.schemas.alert_agent import AlertSetupResult
from app.services.toolbox import Toolbox, ToolCallError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/alerts", tags=["alerts"])
ws_router = APIRouter(tags=["alerts"])


class CreateAlert(BaseModel):
    text: str = Field(min_length=5, max_length=500, examples=["Alert me if TCS crosses 4000"])


@router.post(
    "",
    response_model=AlertSetupResult,
    dependencies=[Depends(rate_limit("alerts", "rate_limit_analysis_per_min"))],
)
async def create_alert(
    body: CreateAlert, request: Request, user: UserRecord = Depends(current_user)
) -> AlertSetupResult:
    finding = await alert_agent.run(
        {"query": body.text, "intent": "alert_setup", "entities": {}, "user_id": str(user.id)},
        request.app.state.agent_deps,
    )
    if finding.status != "ok" or not finding.output:
        raise HTTPException(502, finding.reason or "alert could not be created")
    return AlertSetupResult.model_validate(finding.output)


@router.get("")
async def list_alerts(
    user: UserRecord = Depends(current_user), toolbox: Toolbox = Depends(get_toolbox)
) -> Any:
    try:
        return await toolbox.call("list_alerts", {"user_id": str(user.id)})
    except ToolCallError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.delete("/{alert_id}")
async def delete_alert(
    alert_id: int, user: UserRecord = Depends(current_user), toolbox: Toolbox = Depends(get_toolbox)
) -> Any:
    try:
        out = await toolbox.call("delete_alert", {"user_id": str(user.id), "alert_id": alert_id})
    except ToolCallError as exc:
        raise HTTPException(502, str(exc)) from exc
    if not out.get("deleted"):
        raise HTTPException(404, "alert not found")
    return out


@ws_router.websocket("/ws/alerts")
async def alerts_ws(websocket: WebSocket, token: str = Query(...)) -> None:
    """Push alert hits for the authenticated user (JWT in ?token=, since browsers can't set
    headers on WebSockets). Sends {"type": "ping"} when idle."""
    try:
        user_id = str(decode_token(token))
    except InvalidTokenError:
        await websocket.close(code=4401, reason="invalid token")
        return
    bus = websocket.app.state.alert_bus
    await websocket.accept()
    await websocket.send_json({"type": "ready"})
    listener = bus.listen(user_id, block_ms=websocket.app.state.settings.ws_heartbeat_ms)
    try:
        async for hit in listener:
            if hit is None:
                await websocket.send_json({"type": "ping"})
            else:
                await websocket.send_json({"type": "alert", **hit.model_dump(mode="json")})
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    except Exception as exc:  # noqa: BLE001 - e.g. Redis down: tell the client, then close
        logger.warning("alert stream failed", extra={"error": repr(exc)})
        try:
            await websocket.send_json({"type": "error", "message": "alert stream unavailable"})
            await websocket.close(code=1011)
        except Exception:  # noqa: BLE001
            pass
    finally:
        await listener.aclose()  # type: ignore[attr-defined]
