"""Filings Q&A (SSE) + document listing and PDF serving."""

import asyncio
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel, Field

from app.api.deps import get_graph, get_toolbox, optional_user
from app.api.routes.analyze import ANALYSIS_LIMIT, base_inputs, stream, uid
from app.config import get_settings
from app.providers.base import normalize_symbol
from app.repositories.users import UserRecord
from app.schemas.common import Intent
from app.services.toolbox import Toolbox, ToolCallError

router = APIRouter(prefix="/api/v1/filings", tags=["filings"])


class AskRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    question: str = Field(min_length=3, max_length=1000)
    thread_id: str | None = Field(None, max_length=100)


@router.post("/ask")
async def ask(
    body: AskRequest,
    request: Request,
    graph: CompiledStateGraph[Any, Any, Any, Any] = Depends(get_graph),
    user: UserRecord | None = Depends(optional_user),
    _limit: None = ANALYSIS_LIMIT,
) -> StreamingResponse:
    symbol = normalize_symbol(body.symbol)
    inputs = base_inputs(body.question.strip(), uid(user))
    inputs.update(forced_intent=Intent.FILINGS_QA.value, forced_symbols=[symbol])
    return stream(request, graph, inputs, body.thread_id, "filings")


@router.get("/documents")
async def documents(
    symbol: str | None = Query(None, max_length=32), toolbox: Toolbox = Depends(get_toolbox)
) -> Any:
    args = {"symbol": normalize_symbol(symbol)} if symbol else {}
    try:
        return await toolbox.call("list_documents", args)
    except ToolCallError as exc:
        raise HTTPException(502, str(exc)) from exc


def _safe_file(path: str, filings_dir: str) -> Path | None:
    """Resolve symlinks/.. and refuse anything outside the filings directory."""
    root = Path(filings_dir).resolve()
    file = Path(path).resolve()
    return file if file.is_relative_to(root) and file.is_file() else None


@router.get("/documents/{doc_id}/file")
async def document_file(doc_id: int, toolbox: Toolbox = Depends(get_toolbox)) -> FileResponse:
    """Serve the PDF (open with #page=N for a citation). Only files inside the filings
    directory are served."""
    try:
        detail = await toolbox.call("get_document", {"doc_id": doc_id, "page": 0})
    except ToolCallError as exc:
        raise HTTPException(404, str(exc)) from exc
    path = (detail.get("document") or {}).get("local_path")
    if not path:
        raise HTTPException(404, "document has no local file")
    file = await asyncio.to_thread(_safe_file, path, get_settings().filings_dir)
    if file is None:
        raise HTTPException(404, "file not available")
    return FileResponse(
        file, media_type="application/pdf", filename=file.name, content_disposition_type="inline"
    )
