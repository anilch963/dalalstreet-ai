"""Fakes for agent tests: scripted chat model, LLM factory and MCP toolbox."""

import json
from collections.abc import Callable, Iterable, Iterator
from datetime import date, timedelta
from typing import Any

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from app.analytics.indicators import compute_indicators
from app.analytics.levels import support_resistance
from app.services.toolbox import ToolCallError
from tests.fakes import make_bars

Structured = dict[str, Any]  # schema class name -> instance | callable(messages) -> instance


class FakeChatModel(GenericFakeChatModel):
    """GenericFakeChatModel + with_structured_output + bind_tools (for ReAct agents)."""

    structured: Structured = Field(default_factory=dict)
    structured_calls: list[str] = Field(default_factory=list)

    def bind_tools(self, tools: Any, **kwargs: Any) -> "FakeChatModel":  # type: ignore[override]
        return self

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Any:  # type: ignore[override]
        name = schema.__name__ if isinstance(schema, type) else str(schema)

        def respond(inp: Any) -> Any:
            self.structured_calls.append(name)
            if name not in self.structured:
                raise AssertionError(f"unexpected structured call for {name}")
            v = self.structured[name]
            return v(inp) if callable(v) and not isinstance(v, BaseModel) else v

        return RunnableLambda(respond)


class FakeLLM:
    """LLM factory. `script` feeds tool-calling turns; `text` is the streamed narrative."""

    def __init__(
        self,
        structured: Structured | None = None,
        text: str = "## Summary\nTCS closed at 4100.5 per the data.",
        script: Iterable[AIMessage] = (),
    ) -> None:
        self.structured = structured or {}
        self.text = text
        self.script: list[AIMessage] = list(script)
        self.models: list[FakeChatModel] = []

    def __call__(self, role: str, *, streaming: bool = False) -> FakeChatModel:
        messages: Iterator[AIMessage | str] = (
            iter([self.text]) if role == "reasoning" else iter(list(self.script))
        )
        model = FakeChatModel(
            messages=messages,
            structured=self.structured,
            disable_streaming=role != "reasoning",  # only the narrative streams tokens
        )
        self.models.append(model)
        return model

    @property
    def structured_calls(self) -> list[str]:
        return [c for m in self.models for c in m.structured_calls]


class FakeToolbox:
    def __init__(self, handlers: dict[str, Any]) -> None:
        self.handlers = handlers
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call(self, name: str, args: dict[str, Any] | None = None) -> Any:
        args = args or {}
        self.calls.append((name, args))
        h = self.handlers.get(name)
        if h is None:
            raise ToolCallError(f"tool {name!r} not available")
        if isinstance(h, Exception):
            raise ToolCallError(str(h))
        try:
            return h(**args) if callable(h) else h
        except ToolCallError:
            raise
        except Exception as exc:  # mirror McpToolbox: tool failures surface as ToolCallError
            raise ToolCallError(f"{name} failed: {exc}") from exc

    async def langchain_tools(self, names: Iterable[str]) -> list[BaseTool]:
        def make(name: str) -> BaseTool:
            async def run(**kwargs: Any) -> str:
                try:
                    return json.dumps(await self.call(name, kwargs), default=str)
                except ToolCallError as exc:
                    return f"Error: {exc}"

            schema = {
                "type": "object",
                "properties": {"symbol": {"type": "string"}},
                "additionalProperties": True,
            }
            return StructuredTool.from_function(
                coroutine=run, name=name, description=name, args_schema=schema
            )

        return [make(n) for n in names if n in self.handlers]

    async def aclose(self) -> None:
        return None

    def called(self, name: str) -> list[dict[str, Any]]:
        return [a for n, a in self.calls if n == name]


# --- realistic MCP-shaped tool outputs ------------------------------------------------

SYMBOLS = [
    {
        "symbol": "TCS",
        "name": "Tata Consultancy Services Ltd.",
        "sector": "Information Technology",
        "industry": "IT Services",
    },
    {
        "symbol": "INFY",
        "name": "Infosys Ltd.",
        "sector": "Information Technology",
        "industry": "IT Services",
    },
    {
        "symbol": "HDFCBANK",
        "name": "HDFC Bank Ltd.",
        "sector": "Financial Services",
        "industry": "Private Bank",
    },
    {
        "symbol": "HDFCLIFE",
        "name": "HDFC Life Insurance Company Ltd.",
        "sector": "Financial Services",
        "industry": "Life Insurance",
    },
    {
        "symbol": "RELIANCE",
        "name": "Reliance Industries Ltd.",
        "sector": "Oil Gas & Consumable Fuels",
        "industry": "Refineries",
    },
]


def symbol_lookup(query: str, limit: int = 5) -> list[dict[str, Any]]:
    from app.repositories.market import SymbolInfo
    from app.services.symbol_search import rank_symbols

    infos = [SymbolInfo(**s) for s in SYMBOLS]
    return [m.model_dump() for m in rank_symbols(query, infos, limit)]


def bars_json(n: int = 300) -> list[dict[str, Any]]:
    start = date.today() - timedelta(days=int(n * 1.45))
    return [b.model_dump(mode="json") for b in make_bars(n, start=start, base=3800, drift=1.0)]


def market_handlers(**overrides: Any) -> dict[str, Any]:
    bars = make_bars(300, base=3800, drift=1.0)
    last = bars[-1]

    def quote(symbol: str) -> dict[str, Any]:
        return {
            "symbol": symbol,
            "price": last.close,
            "previous_close": bars[-2].close,
            "change": round(last.close - bars[-2].close, 4),
            "change_pct": 0.123,
            "volume": 1_234_567,
            "trade_date": str(last.date),
            "as_of": "2026-11-18T15:30:00",
            "source": "fake",
        }

    handlers: dict[str, Any] = {
        "symbol_lookup": symbol_lookup,
        "get_quote": quote,
        "get_ohlcv": lambda symbol, days=180, interval="1d": {
            "symbol": symbol,
            "interval": "1d",
            "bars": bars_json(),
            "source": "fake",
        },
        "get_index": lambda name="NIFTY 50": {
            "symbol": "NIFTY50",
            "price": 25188.3,
            "previous_close": 25387.4,
            "change": -199.1,
            "change_pct": -0.784,
            "trade_date": "2026-11-18",
            "as_of": "x",
            "source": "fake",
        },
        "get_market_breadth": lambda index="NIFTY 50": {
            "index": "NIFTY 50",
            "as_of": "2026-11-18",
            "advances": 18,
            "declines": 32,
            "unchanged": 0,
            "total": 50,
            "missing": [],
            "advance_decline_ratio": 0.56,
            "top_gainers": [],
            "top_losers": [],
        },
        "compute_indicators": lambda symbol, lookback_days=450: compute_indicators(
            symbol, bars
        ).model_dump(mode="json"),
        "support_resistance": lambda symbol, lookback_days=180, swing_window=5: support_resistance(
            symbol, bars, bars[-2]
        ).model_dump(mode="json"),
    }
    handlers.update(overrides)
    return handlers


def tool_call(name: str, args: dict[str, Any], call_id: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


def raises(exc: Exception) -> Callable[..., Any]:
    def f(*a: Any, **k: Any) -> Any:
        raise exc

    return f


def last_human(messages: Any) -> str:
    msgs: list[BaseMessage] = messages if isinstance(messages, list) else messages.to_messages()
    return str(msgs[-1].content)
