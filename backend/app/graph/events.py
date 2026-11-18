"""Map LangGraph astream_events to the SSE protocol used by the frontend.

Events: run_started, routed, plan, agent_started, agent_finished, token, report, error, done.
"""

import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from langgraph.graph.state import CompiledStateGraph

from app.agents.synthesizer import STREAM_TAG
from app.graph.builder import node_names

logger = logging.getLogger(__name__)


def sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str, ensure_ascii=False)}\n\n"


def _status(node: str, output: Any) -> str:
    if isinstance(output, dict):
        finding = (output.get("findings") or {}).get(node)
        if isinstance(finding, dict) and "status" in finding:
            return str(finding["status"])
        guard = output.get("guardrail")
        if node == "guardrail" and isinstance(guard, dict):
            return "ok" if guard.get("passed") else "revise"
    return "ok"


async def stream_analysis(
    graph: CompiledStateGraph[Any, Any, Any, Any],
    inputs: dict[str, Any],
    thread_id: str,
    on_report: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    callbacks: list[Any] | None = None,
    on_done: Callable[[], dict[str, Any]] | None = None,
) -> AsyncIterator[str]:
    config: dict[str, Any] = {"configurable": {"thread_id": thread_id}, "recursion_limit": 50}
    if callbacks:
        config["callbacks"] = callbacks
    nodes = node_names(graph)
    started: dict[str, float] = {}
    yield sse("run_started", {"thread_id": thread_id})
    try:
        async for ev in graph.astream_events(inputs, config, version="v2"):
            kind, name = ev["event"], ev.get("name")
            node = (ev.get("metadata") or {}).get("langgraph_node")
            if kind == "on_chain_start" and name in nodes and node == name:
                started[ev["run_id"]] = time.perf_counter()
                yield sse("agent_started", {"agent": name})
            elif kind == "on_chain_end" and name in nodes and node == name:
                t0 = started.pop(ev["run_id"], None)
                output = (ev.get("data") or {}).get("output")
                yield sse(
                    "agent_finished",
                    {
                        "agent": name,
                        "status": _status(name, output),
                        "duration_ms": int((time.perf_counter() - t0) * 1000) if t0 else None,
                    },
                )
                if name == "router" and isinstance(output, dict):
                    yield sse(
                        "routed",
                        {"intent": output.get("intent"), "entities": output.get("entities")},
                    )
                elif name == "supervisor" and isinstance(output, dict):
                    yield sse("plan", {"plan": output.get("plan", [])})
                elif name == "guardrail" and isinstance(output, dict):
                    g = output.get("guardrail") or {}
                    if g and not g.get("final"):
                        yield sse(
                            "revision",
                            {
                                "revision": output.get("revision"),
                                "unverified": g.get("unverified"),
                                "advice_phrases": g.get("advice_phrases"),
                            },
                        )
            elif kind == "on_chat_model_stream" and STREAM_TAG in (ev.get("tags") or []):
                chunk = (ev.get("data") or {}).get("chunk")
                text = getattr(chunk, "content", "")
                if isinstance(text, str) and text:
                    yield sse("token", {"text": text})
        state = await graph.aget_state(config)
        report = state.values.get("report")
        if report:
            yield sse("report", report)  # send first; persistence must not delay the user
            if on_report:
                try:
                    await on_report(report)
                except Exception as exc:  # noqa: BLE001 - persistence is best-effort
                    logger.warning("report persistence failed", extra={"error": repr(exc)})
        else:
            yield sse("error", {"message": "analysis finished without a report"})
    except Exception as exc:  # noqa: BLE001
        logger.exception("analysis stream failed")
        yield sse("error", {"message": f"{type(exc).__name__}: {exc}"})
    yield sse("done", on_done() if on_done else {})
