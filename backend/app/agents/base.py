"""Shared agent plumbing: dependencies, prompts, safe execution, evidence helpers."""

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.llm import LLMFactory
from app.schemas.common import Finding, Metric
from app.services.toolbox import Toolbox, ToolCallError

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

NUMBERS_RULE = (
    "Never invent numbers. Every number you mention must appear verbatim in the tool data "
    "provided. If a value is missing, say it is unavailable."
)
COMPLIANCE_RULE = (
    "Never give buy/sell/hold/accumulate recommendations, target prices or guarantees. "
    "Describe what the data shows; do not tell the reader what to do."
)


@dataclass
class AgentDeps:
    toolbox: Toolbox
    llm: LLMFactory
    agent_timeout_s: float = 20.0


@lru_cache
def load_prompt(name: str) -> str:
    text = (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")
    return text.replace("{NUMBERS_RULE}", NUMBERS_RULE).replace(
        "{COMPLIANCE_RULE}", COMPLIANCE_RULE
    )


def to_json(data: Any, limit: int = 12000) -> str:
    """Compact JSON for prompts, truncated to keep token use bounded."""
    text = json.dumps(data, default=str, ensure_ascii=False, separators=(",", ":"))
    return text if len(text) <= limit else text[:limit] + "…(truncated)"


async def call_tool(
    toolbox: Toolbox, evidence: dict[str, Any], label: str, name: str, args: dict[str, Any]
) -> Any:
    """Call a tool and record the result (or error) under evidence[label]."""
    try:
        result = await toolbox.call(name, args)
    except ToolCallError as exc:
        evidence[label] = {"error": str(exc), "tool": name}
        return None
    evidence[label] = result
    return result


def metric(
    name: str,
    value: Any,
    source: str,
    unit: str | None = None,
    symbol: str | None = None,
    as_of: Any = None,
) -> Metric | None:
    if value is None:
        return None
    if isinstance(value, float):
        value = round(value, 4)
    return Metric(
        name=name,
        value=value,
        unit=unit,
        symbol=symbol,
        source=source,
        as_of=str(as_of) if as_of is not None else None,
    )


def compact(metrics: list[Metric | None]) -> list[Metric]:
    return [m for m in metrics if m is not None]


AgentFn = Callable[[dict[str, Any], AgentDeps], Awaitable[Finding]]


async def run_safely(name: str, fn: AgentFn, inputs: dict[str, Any], deps: AgentDeps) -> Finding:
    """Run an agent with a timeout; failures become a `failed` Finding, never an exception."""
    started = datetime.now(UTC)
    t0 = time.perf_counter()
    try:
        async with asyncio.timeout(deps.agent_timeout_s):
            finding = await fn(inputs, deps)
    except TimeoutError:
        finding = Finding(
            agent=name, status="failed", reason=f"timed out after {deps.agent_timeout_s:.0f}s"
        )
    except Exception as exc:  # noqa: BLE001 - graph must keep going
        logger.exception("agent failed", extra={"agent": name})
        finding = Finding(agent=name, status="failed", reason=f"{type(exc).__name__}: {exc}")
    finding.started_at = started
    finding.duration_ms = int((time.perf_counter() - t0) * 1000)
    return finding


async def interpret[T: BaseModel](
    deps: AgentDeps, prompt: str, schema: type[T], query: str, data: Any, limit: int = 12000
) -> T:
    """One structured LLM call over tool data. The LLM never sees anything but `data`."""
    from langchain_core.messages import HumanMessage, SystemMessage

    llm = deps.llm("specialist").with_structured_output(schema)
    result = await llm.ainvoke(
        [
            SystemMessage(load_prompt(prompt)),
            HumanMessage(f"User question: {query}\n\nTool data (JSON):\n{to_json(data, limit)}"),
        ]
    )
    return schema.model_validate(result)


def usable(evidence: dict[str, Any]) -> dict[str, Any]:
    """Evidence entries that are real tool results (not recorded errors)."""
    return {k: v for k, v in evidence.items() if not (isinstance(v, dict) and "error" in v)}


def tool_errors(evidence: dict[str, Any]) -> str:
    return "; ".join(
        str(v["error"]) for v in evidence.values() if isinstance(v, dict) and "error" in v
    )


def numbered_headlines(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compact, indexed headline list for the LLM (it answers with indices only)."""
    return [
        {
            "index": i,
            "title": it.get("title"),
            "source": it.get("source"),
            "published_at": it.get("published_at"),
            "summary": (it.get("summary") or "")[:280],
        }
        for i, it in enumerate(items)
    ]


def headline_from(item: dict[str, Any], why: str | None = None) -> dict[str, Any]:
    return {
        "title": item.get("title", ""),
        "url": item.get("url", ""),
        "source": item.get("source", ""),
        "published_at": item.get("published_at"),
        "why_it_matters": why,
    }


def output_of(finding: dict[str, Any] | None, model: type[BaseModel]) -> BaseModel | None:
    if not finding or finding.get("status") != "ok" or not finding.get("output"):
        return None
    return model.model_validate(finding["output"])
