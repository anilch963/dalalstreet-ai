"""Streaming analysis endpoints (Server-Sent Events)."""

import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel, Field

from app.api.deps import get_graph, optional_user, rate_limit
from app.graph.events import stream_analysis
from app.models import Report
from app.observability import RequestUsage
from app.providers.base import normalize_index, normalize_symbol
from app.repositories.users import UserRecord
from app.schemas.common import Intent

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["analysis"])
ANALYSIS_LIMIT = Depends(rate_limit("analysis", "rate_limit_analysis_per_min"))

SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


class AnalyzeStockRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    question: str | None = Field(None, max_length=1000)
    thread_id: str | None = Field(None, max_length=100)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    thread_id: str | None = Field(None, max_length=100)


def uid(user: UserRecord | None) -> str | None:
    return str(user.id) if user else None


def base_inputs(query: str, user_id: str | None = None) -> dict[str, Any]:
    # Explicit None so a forced value from a previous turn on the same thread is cleared.
    return {
        "query": query,
        "user_id": user_id,
        "forced_intent": None,
        "forced_symbols": None,
        "forced_sector": None,
        "forced_index": None,
    }


def report_saver(request: Request, kind: str) -> Any:
    async def save(report: dict[str, Any]) -> None:
        sessionmaker = getattr(request.app.state, "sessionmaker", None)
        if sessionmaker is None:
            return
        subject = report.get("subject") or {}
        async with sessionmaker() as s:
            s.add(
                Report(
                    kind=kind,
                    subject=", ".join(subject.get("symbols") or [])
                    or subject.get("sector")
                    or subject.get("index"),
                    query=report.get("query", ""),
                    content=report,
                    markdown=report.get("markdown"),
                )
            )
            await s.commit()

    return save


def stream(
    request: Request,
    graph: CompiledStateGraph[Any, Any, Any, Any],
    inputs: dict[str, Any],
    thread_id: str | None,
    kind: str,
) -> StreamingResponse:
    tid = thread_id or uuid.uuid4().hex
    usage = RequestUsage(kind, tid)
    return StreamingResponse(
        stream_analysis(
            graph,
            inputs,
            tid,
            on_report=report_saver(request, kind),
            callbacks=usage.callbacks,
            on_done=usage.finish,
        ),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.post("/analyze/stock")
async def analyze_stock(
    body: AnalyzeStockRequest,
    request: Request,
    graph: CompiledStateGraph[Any, Any, Any, Any] = Depends(get_graph),
    user: UserRecord | None = Depends(optional_user),
    _limit: None = ANALYSIS_LIMIT,
) -> StreamingResponse:
    symbol = normalize_symbol(body.symbol)
    inputs = base_inputs(body.question or f"Analyse {symbol}", uid(user))
    inputs.update(forced_intent=Intent.STOCK_DEEP_DIVE.value, forced_symbols=[symbol])
    return stream(request, graph, inputs, body.thread_id, "stock")


class AnalyzeSectorRequest(BaseModel):
    sector: str = Field(min_length=2, max_length=80)
    question: str | None = Field(None, max_length=1000)
    thread_id: str | None = Field(None, max_length=100)


class AnalyzeIndexRequest(BaseModel):
    index: str = Field("NIFTY 50", min_length=2, max_length=30)
    question: str | None = Field(None, max_length=1000)
    thread_id: str | None = Field(None, max_length=100)


@router.post("/analyze/sector")
async def analyze_sector(
    body: AnalyzeSectorRequest,
    request: Request,
    graph: CompiledStateGraph[Any, Any, Any, Any] = Depends(get_graph),
    user: UserRecord | None = Depends(optional_user),
    _limit: None = ANALYSIS_LIMIT,
) -> StreamingResponse:
    inputs = base_inputs(body.question or f"How is the {body.sector} sector doing?", uid(user))
    inputs.update(forced_intent=Intent.SECTOR_ANALYSIS.value, forced_sector=body.sector)
    return stream(request, graph, inputs, body.thread_id, "sector")


@router.post("/analyze/index")
async def analyze_index(
    body: AnalyzeIndexRequest,
    request: Request,
    graph: CompiledStateGraph[Any, Any, Any, Any] = Depends(get_graph),
    user: UserRecord | None = Depends(optional_user),
    _limit: None = ANALYSIS_LIMIT,
) -> StreamingResponse:
    try:
        normalize_index(body.index)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    inputs = base_inputs(body.question or f"Why did {body.index} move today?", uid(user))
    inputs.update(forced_intent=Intent.INDEX_MOVE.value, forced_index=body.index)
    return stream(request, graph, inputs, body.thread_id, "index")


@router.post("/chat")
async def chat(
    body: ChatRequest,
    request: Request,
    graph: CompiledStateGraph[Any, Any, Any, Any] = Depends(get_graph),
    user: UserRecord | None = Depends(optional_user),
    _limit: None = ANALYSIS_LIMIT,
) -> StreamingResponse:
    inputs = base_inputs(body.message.strip(), uid(user))
    return stream(request, graph, inputs, body.thread_id, "chat")
