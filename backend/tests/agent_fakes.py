"""Fakes for agent tests: scripted chat model, LLM factory and MCP toolbox."""

import inspect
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
            out = h(**args) if callable(h) else h
            return await out if inspect.isawaitable(out) else out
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
    handlers.update(phase3_handlers())
    handlers.update(filings_handlers())
    handlers["risk_metrics"] = lambda symbol: {
        "symbol": symbol,
        "as_of": "2026-11-18",
        "volatility_20d_annualized_pct": 24.5,
        "volatility_1y_annualized_pct": 22.1,
        "beta_vs_nifty_1y": 0.82,
        "correlation_vs_nifty_1y": 0.61,
        "max_drawdown_1y_pct": -18.4,
        "observations": 251,
    }
    handlers.update(overrides)
    return handlers


def news_item(
    i: int,
    title: str,
    days_ago: float = 1,
    symbols: list[str] | None = None,
    source: str = "et_markets",
) -> dict[str, Any]:
    from datetime import UTC, datetime

    ts = datetime.now(UTC) - timedelta(days=days_ago)
    return {
        "url_hash": f"h{i}",
        "url": f"https://news.test/{i}",
        "title": title,
        "summary": f"summary {i}",
        "source": source,
        "published_at": ts.isoformat(),
        "symbols": symbols or [],
    }


NEWS = [
    news_item(0, "TCS wins $2 billion deal from European bank", 1, ["TCS"]),
    news_item(1, "IT stocks slide as US visa fee hike weighs", 2, ["TCS", "INFY"]),
    news_item(2, "TCS Q2 profit beats estimates", 10, ["TCS"]),
    news_item(3, "Sensex, Nifty end lower on FII selling", 0.5),
]


def phase3_handlers() -> dict[str, Any]:
    def member(s, n, d, w, m):  # type: ignore[no-untyped-def]
        return {
            "symbol": s,
            "name": n,
            "close": 100.0,
            "change_1d_pct": d,
            "change_1w_pct": w,
            "change_1m_pct": m,
        }

    it = {
        "sector": "Information Technology",
        "members": [
            member("INFY", "Infosys", 1.2, 2.0, 4.0),
            member("TCS", "TCS", -0.5, 1.0, -3.0),
        ],
        "avg_change_1d_pct": 0.35,
        "avg_change_1w_pct": 1.5,
        "avg_change_1m_pct": 0.5,
        "advances_1d": 1,
        "declines_1d": 1,
    }
    fin = {
        "sector": "Financial Services",
        "members": [member("HDFCBANK", "HDFC Bank", -1.0, -2.0, 1.0)],
        "avg_change_1d_pct": -1.0,
        "avg_change_1w_pct": -2.0,
        "avg_change_1m_pct": 1.0,
        "advances_1d": 0,
        "declines_1d": 1,
    }
    sector_perf = {
        "index": "NIFTY 50",
        "as_of": "2026-11-18",
        "index_avg_change_1d_pct": -0.2,
        "index_avg_change_1w_pct": 0.4,
        "index_avg_change_1m_pct": 0.9,
        "sectors": [it, fin],
        "missing": [],
        "source": "fake",
    }
    fii_rows = [
        {
            "trade_date": f"2026-11-{18 - i:02d}",
            "fii_buy": 10000.0,
            "fii_sell": 12000.0,
            "fii_net": -2000.0 + i * 100,
            "dii_buy": 11000.0,
            "dii_sell": 9000.0,
            "dii_net": 2000.0,
            "source": "nse",
        }
        for i in range(5)
    ]
    from app.analytics.flows import fii_dii_trend
    from app.repositories.market import FiiDiiRow

    trend = fii_dii_trend([FiiDiiRow(**r) for r in fii_rows], 30).model_dump(mode="json")

    def ratios(s, pe):  # type: ignore[no-untyped-def]
        return {
            "symbol": s,
            "as_of": "2026-11-18T00:00:00Z",
            "pe_ttm": pe,
            "pb": 7.3,
            "roe_pct": 45.57,
            "net_margin_pct": 18.22,
            "market_cap_cr": 865012.34,
            "dividend_yield_pct": 1.99,
            "debt_to_equity": 9.83,
            "source": "fake",
        }

    def quarter(lbl, pe, rev, np_):  # type: ignore[no-untyped-def]
        return {
            "period_end": pe,
            "fiscal_year": 2027,
            "quarter": 2,
            "label": lbl,
            "revenue_cr": rev,
            "net_profit_cr": np_,
            "net_margin_pct": round(np_ / rev * 100, 2),
            "revenue_yoy_pct": None,
            "revenue_qoq_pct": 1.26,
            "eps": 38.4,
        }

    return {
        "sector_performance": lambda index="NIFTY 50", sector=None: sector_perf,
        "search_news": lambda symbol=None, query=None, sector=None, days=7, limit=20: {
            "symbol": symbol,
            "query": query,
            "days": days,
            "items": [n for n in NEWS if (symbol is None or symbol in n["symbols"])][:limit],
            "count": 0,
        },
        "search_global_news": lambda query, days=3, limit=15: {
            "symbol": None,
            "query": query,
            "days": days,
            "count": 2,
            "items": [
                news_item(10, f"Global: {query[:20]} headline A", 1, source="google_news"),
                news_item(11, f"Global: {query[:20]} headline B", 2, source="google_news"),
            ],
        },
        "get_fii_dii": lambda days=10: {
            "days_requested": days,
            "days_available": 5,
            "rows": fii_rows[:days],
            "fii_net_total": -9000.0,
            "dii_net_total": 10000.0,
            "unit": "INR crore",
        },
        "fii_dii_trend": lambda days=30: trend,
        "get_global_indices": lambda: [
            {
                "key": "brent",
                "name": "Brent Crude",
                "price": 91.78,
                "previous_close": 93.14,
                "change": -1.36,
                "change_pct": -1.46,
                "unit": "USD/bbl",
                "trade_date": "2026-11-18",
                "as_of": "x",
                "source": "fake",
            },
            {
                "key": "sp500",
                "name": "S&P 500",
                "price": 7340.53,
                "previous_close": 7416.59,
                "change": -76.06,
                "change_pct": -1.026,
                "unit": "points",
                "trade_date": "2026-11-17",
                "as_of": "x",
                "source": "fake",
            },
        ],
        "get_ratios": lambda symbol: ratios(symbol, 16.76),
        "get_peers": lambda symbol, limit=5: {
            "symbol": symbol,
            "basis": "industry: IT Services",
            "target": ratios(symbol, 16.76),
            "peers": [ratios("INFY", 22.1)],
            "peer_median": {"pe_ttm": 22.1, "pb": 7.3},
            "unavailable": [],
        },
        "get_shareholding": lambda symbol: {
            "symbol": symbol,
            "promoter_or_insider_pct": 71.79,
            "institutions_pct": 17.64,
            "source": "fake",
            "note": "n",
        },
        "get_quarterly_results": lambda symbol, quarters=8: {
            "symbol": symbol,
            "consolidated": True,
            "source": "fake",
            "quarters": [
                quarter("Q2 FY27", "2026-09-30", 73188.0, 13884.0),
                quarter("Q1 FY27", "2026-06-30", 72275.0, 13349.0),
            ],
        },
        "results_calendar": lambda days_ahead=30, days_back=7, symbol=None: {
            "start": "2026-11-01",
            "end": "2027-02-01",
            "symbol": symbol,
            "source": "fake",
            "events": [
                {
                    "symbol": symbol or "TCS",
                    "event": "results",
                    "event_date": "2027-01-09",
                    "eps_estimate_avg": 40.1,
                    "revenue_estimate_avg_cr": 75000.0,
                    "source": "fake",
                }
            ],
        },
    }


def tool_call(name: str, args: dict[str, Any], call_id: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


def raises(exc: Exception) -> Callable[..., Any]:
    def f(*a: Any, **k: Any) -> Any:
        raise exc

    return f


def last_human(messages: Any) -> str:
    msgs: list[BaseMessage] = messages if isinstance(messages, list) else messages.to_messages()
    return str(msgs[-1].content)


def all_structured() -> Structured:
    """Valid structured LLM outputs for every specialist schema."""
    from app.schemas.fii_dii_flow import FlowAnalysis
    from app.schemas.filings_rag import FilingsAnswerLLM
    from app.schemas.fundamental import FundamentalAnalysis, FundamentalReport
    from app.schemas.geo_risk import GeoRiskLLM, RegionRiskLLM
    from app.schemas.global_macro import MacroViewLLM
    from app.schemas.india_news import HeadlinePick, NewsDigestLLM
    from app.schemas.market_data import MarketDataAnalysis
    from app.schemas.quarterly_results import ResultsAnalysis, ResultsReport
    from app.schemas.risk_scorer import RiskExplanationLLM
    from app.schemas.sector import SectorAnalysis
    from app.schemas.sentiment import HeadlineScore, SentimentScoresLLM
    from app.schemas.technical import TechnicalAnalysis

    return {
        "MarketDataAnalysis": MarketDataAnalysis(price_action="up", summary="TCS rose."),
        "TechnicalAnalysis": TechnicalAnalysis(
            symbol="TCS", trend="uptrend", momentum="positive", key_levels="k", summary="Uptrend."
        ),
        "FundamentalReport": FundamentalReport(
            analyses=[
                FundamentalAnalysis(
                    symbol="TCS",
                    valuation_vs_peers="discount",
                    profitability="strong",
                    balance_sheet="strong",
                    summary="P/E 16.76 vs peer median 22.1.",
                )
            ]
        ),
        "ResultsReport": ResultsReport(
            analyses=[
                ResultsAnalysis(
                    symbol="TCS",
                    latest_quarter="Q2 FY27",
                    revenue_trend="improving",
                    profit_trend="improving",
                    margin_trend="stable",
                    summary="Revenue 73188 cr.",
                )
            ]
        ),
        "SectorAnalysis": SectorAnalysis(
            sector="Information Technology",
            relative_performance="outperforming",
            leaders=["INFY"],
            laggards=["TCS"],
            summary="IT up.",
        ),
        "NewsDigestLLM": NewsDigestLLM(
            picks=[HeadlinePick(index=0, why_it_matters="deal")],
            tone="positive",
            summary="Deal win.",
        ),
        "SentimentScoresLLM": SentimentScoresLLM(
            scores=[HeadlineScore(index=i, score=s) for i, s in enumerate([0.8, -0.4, 0.5, -0.2])],
            summary="Mixed.",
        ),
        "FlowAnalysis": FlowAnalysis(
            fii_stance="net_selling", dii_stance="net_buying", summary="FIIs sold."
        ),
        "MacroViewLLM": MacroViewLLM(
            risk_tone="risk_off",
            india_impact="Crude lower.",
            picks=[HeadlinePick(index=1, why_it_matters="x")],
            summary="Risk-off.",
        ),
        "FilingsAnswerLLM": FilingsAnswerLLM(
            answer_found=True,
            answer="Management said deal wins were strong at $10 billion TCV [1]. "
            "Pipeline remains healthy [2][9].",
        ),
        "RiskExplanationLLM": RiskExplanationLLM(summary="Volatility drives the score."),
        "GeoRiskLLM": GeoRiskLLM(
            risks=[
                RegionRiskLLM(
                    region="us_trade",
                    headline_indices=[0],
                    impact="headwind",
                    severity="medium",
                    explanation="Visa fees.",
                )
            ],
            overall_level="elevated",
            summary="Visa risk.",
        ),
    }


def agent_deps(**overrides: Any) -> tuple[Any, FakeToolbox, FakeLLM]:
    """AgentDeps wired to fake tools (overridable per tool) and fake LLM outputs."""
    from app.agents.base import AgentDeps

    tb = FakeToolbox(market_handlers(**overrides))
    llm = FakeLLM(structured=all_structured())
    return AgentDeps(toolbox=tb, llm=llm), tb, llm


def agent_inputs(**entities: Any) -> dict[str, Any]:
    return {
        "query": "q",
        "intent": "stock_deep_dive",
        "entities": {"symbols": ["TCS"], "sector": "Information Technology", **entities},
    }


FILING_HITS = [
    {
        "chunk_id": 1,
        "document_id": 7,
        "doc_title": "TCS Q2 FY27 Earnings Call Transcript",
        "symbol": "TCS",
        "doc_type": "concall_transcript",
        "fiscal_year": 2027,
        "quarter": 2,
        "page_start": 4,
        "page_end": 4,
        "is_table": False,
        "content": "Our order book TCV for the quarter was $10 billion, with strong deal wins.",
        "source_url": "https://tcs.test/q2.pdf",
        "score": 0.03,
    },
    {
        "chunk_id": 2,
        "document_id": 7,
        "doc_title": "TCS Q2 FY27 Earnings Call Transcript",
        "symbol": "TCS",
        "doc_type": "concall_transcript",
        "fiscal_year": 2027,
        "quarter": 2,
        "page_start": 5,
        "page_end": 6,
        "is_table": False,
        "content": "The pipeline remains healthy across verticals.",
        "source_url": "https://tcs.test/q2.pdf",
        "score": 0.02,
    },
]


def filings_handlers(cache: dict[str, Any] | None = None) -> dict[str, Any]:
    store = {} if cache is None else cache

    def lookup(question: str, symbol: str | None = None) -> dict[str, Any]:
        hit = store.get(f"{symbol}:{question}")
        return {"hit": hit is not None, "answer": hit}

    def save(question: str, answer: dict[str, Any], symbol: str | None = None) -> dict[str, Any]:
        store[f"{symbol}:{question}"] = answer
        return {"stored": True}

    return {
        "vector_search": lambda query, symbol=None, k=8, **kw: {
            "query": query,
            "filters": {"symbol": symbol},
            "hits": FILING_HITS[:k],
            "method": "hybrid(vector+fts)+rrf",
        },
        "answer_cache_lookup": lookup,
        "answer_cache_store": save,
    }
