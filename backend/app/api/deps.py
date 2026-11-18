from typing import Any

from fastapi import HTTPException, Request
from langgraph.graph.state import CompiledStateGraph

from app.services.toolbox import Toolbox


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
