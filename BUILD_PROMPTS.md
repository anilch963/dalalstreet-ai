# Build Prompts for Claude Code (VS Code)

**Setup once:**
1. Create an empty folder `dalalstreet-ai`, then `git init` it.
2. Put `README.md` and `CLAUDE.md` in the root.
3. Open the folder in VS Code and start Claude Code.
4. Paste **one phase prompt at a time**. Run and test each phase before starting the next.
   Tip: run `/clear` between phases so the context stays small (CLAUDE.md is reloaded automatically).

---

## Phase 0 — Foundations

```
Read CLAUDE.md and README.md fully. We are starting Phase 0 (Foundations).

Build:
1. The full folder structure from README section 11 (empty __init__.py / placeholder files are fine for later phases).
2. backend/: pyproject.toml (uv), FastAPI app factory in app/main.py, config.py with pydantic-settings,
   /health and /metrics endpoints, async SQLAlchemy setup + Alembic, async Redis client service,
   structured logging (JSON), CORS for localhost:5173.
3. Postgres models: User, Watchlist, WatchlistItem, Symbol (symbol, name, isin, sector, industry, index_membership),
   OhlcvDaily, FiiDiiDaily, QuarterlyResult, NewsItem, Report, AlertRule. Create the first migration.
4. A seed script that loads NIFTY 50 constituents with sector mapping into Symbol.
5. frontend/: Vite + React + TS + Tailwind + shadcn/ui, a layout with sidebar routes for the 7 pages in README section 13
   (placeholder content), and a typed API client calling /health.
6. docker-compose.yml with api, frontend, redis (redis-stack), postgres (pgvector/pgvector:pg16). Healthchecks included.
7. .env.example, .gitignore, ruff/black config, a GitHub Actions ci.yml running lint + pytest.

Show me your plan and file list first, then implement. Finish with how to run it and a test that /health returns 200.
```

---

## Phase 1 — Data layer + first MCP servers

```
Phase 1: data ingestion and MCP servers. Follow CLAUDE.md.

1. MarketDataProvider protocol + YFinanceProvider (dev). Methods: get_quote, get_ohlcv, get_index (NIFTY 50 = ^NSEI,
   SENSEX = ^BSESN, BANK NIFTY = ^NSEBANK), get_global (S&P 500, Nasdaq, crude, gold, USD-INR, US 10Y).
2. ARQ workers + schedules (IST): ingest_prices (EOD 16:00, backfill 2 years for NIFTY 50),
   ingest_fii_dii (18:30, from NSE's daily FII/DII report with a polite User-Agent, retries and graceful failure),
   ingest_news (every 10 min from ET Markets, Moneycontrol, Business Standard RSS; dedupe by URL hash; tag symbols).
3. Redis caching layer: quotes (15s in market hours, 12h after close), OHLCV until next EOD. Use a decorator.
4. MCP servers with FastMCP over SSE:
   - market-data-mcp (8101): get_quote, get_ohlcv, get_index, get_market_breadth, symbol_lookup, get_global_indices
   - technicals-mcp (8102): compute_indicators (RSI14, MACD, EMA20/50/200, ADX, Supertrend, Bollinger, volume vs 20d avg),
     support_resistance (pivot + swing high/low)
   - flows-mcp (8103): get_fii_dii(days), fii_dii_trend
   - news-mcp (8104): search_news(symbol|query, days), search_global_news(query)
5. Add all MCP servers to docker-compose and backend/app/services/mcp_client.py using MultiServerMCPClient.
6. Tests for each MCP tool with mocked data.

Show the plan first. At the end, show me a script that calls each MCP tool for RELIANCE and prints results.
```

---

## Phase 2 — LangGraph core + first 5 agents (end-to-end)

```
Phase 2: first working multi-agent flow. Follow CLAUDE.md and README sections 4 and 5.

1. graph/state.py: AnalysisState exactly as in README section 5 (findings merged with operator.or_, citations with operator.add).
2. Agents (each with prompt file, Pydantic schema and unit test):
   - Supervisor: builds the plan from intent using the intent→agents table in README section 5
   - Intent & Entity Router: intent classification + symbol resolution (fuzzy match on Symbol table, handle
     ambiguity like "HDFC" → ask or pick HDFCBANK with note), sector lookup, timeframe
   - Market Data agent
   - Technical Analysis agent (create_react_agent with technicals + market-data MCP tools)
   - Report Synthesizer: structured JSON report + markdown summary + disclaimer
3. graph/builder.py: START → supervisor → router → fan-out with Send → specialists → synthesizer → END.
   Use AsyncRedisSaver as checkpointer. Unknown agents in plan are skipped with a warning (others come in Phase 3).
4. API: POST /api/v1/analyze/stock and POST /api/v1/chat with SSE streaming of node events
   (event types: agent_started, agent_finished, token, report). Use graph.astream_events.
5. Frontend: AI Chat page consuming SSE with a live "agent trace" side panel (agent name, status, duration),
   and the Stock Detail page showing the report + a lightweight-charts candlestick with EMA overlays.

Show plan first. Done when "Analyse TCS" in the chat streams agent steps and returns a report.
```

---

## Phase 3 — Remaining specialist agents

```
Phase 3: add the remaining specialist agents and MCP servers. Follow CLAUDE.md and README section 4.

1. fundamentals-mcp (8105): get_ratios, get_quarterly_results, get_shareholding, get_peers, results_calendar.
   Dev source: yfinance financials + quarterly_financials; store in Postgres. Keep an adapter interface for
   BSE/NSE XBRL filings later.
2. Agents: Sector Analysis, India News, Global Macro, Quarterly Results, Fundamental Analysis, FII/DII Flow,
   Regional & Geopolitical Risk (with a YAML exposure map: region/event → sectors, e.g. Middle East → OMCs, aviation,
   paints; US tariffs/visas → IT, pharma; China → metals, chemicals; monsoon → FMCG, autos, agri),
   Sentiment (LLM scoring -1..+1, aggregated 7d/30d).
3. Run all specialists in parallel via Send; add per-agent timeout (20s) and a failure path that records
   {"status":"failed","reason":...} in findings instead of crashing the graph.
4. Endpoints: /analyze/sector, /analyze/index, /market/overview, /flows/fii-dii, /results/calendar, /sectors/heatmap.
5. Frontend: Market Overview, Sector Heatmap (treemap), FII/DII dashboard, Results Calendar pages.

Plan first. Done when "Why did NIFTY move today?" and "How is the IT sector doing?" produce full reports.
```

---

## Phase 4 — RAG over filings

```
Phase 4: Filings RAG. Follow CLAUDE.md and README section 7.

1. Ingestion: download PDFs (annual reports, results, concall transcripts, investor presentations) for a configurable
   list of symbols from a local folder or URLs list first (data/filings/manifest.yaml); exchange polling as an optional adapter.
2. Parse with PyMuPDF, table-aware chunking (~800 tokens, 100 overlap, tables kept whole),
   metadata {symbol, doc_type, fiscal_year, quarter, page, source_url}.
3. Embeddings (text-embedding-3-large) into pgvector; hybrid search (pgvector + Postgres full-text BM25-style),
   reciprocal rank fusion, then rerank with a cross-encoder (bge-reranker-base via sentence-transformers).
4. filings-mcp (8106): vector_search, get_document, list_documents.
5. Filings RAG agent returning answers with [doc, page] citations. Add to the stock_deep_dive and results_preview plans.
6. RedisVL SemanticCache for RAG answers (24h TTL).
7. Frontend: "Filings Q&A" tab on Stock Detail with clickable citations.

Plan first. Done when "What did TCS management say about deal wins?" returns a cited answer.
```

---

## Phase 5 — Risk, guardrails and evals

```
Phase 5: quality layer. Follow CLAUDE.md and README section 10.

1. Risk Scorer agent: weighted composite of technical, fundamental, flows, sentiment, event risk
   (results within 7 days, ex-dividend), volatility (20d), beta vs NIFTY. Weights in config.
2. Guardrail & Fact-Check agent: extract every number from the report and verify against tool outputs in state (±0.5%),
   check citation coverage, block advice language (buy/sell/accumulate/target price/guaranteed), add disclaimer.
   On failure loop back to Synthesizer with corrections, max 2 retries (conditional edge as in README).
3. evals/: golden datasets (router 100+ queries, RAG QA 30+, reports 20), tests for router accuracy, agent-plan
   precision/recall, RAGAS faithfulness/context precision, numeric accuracy, compliance, and a technical-signal backtest
   script on NIFTY 50.
4. LangSmith tracing toggled by env var; log tokens and cost per request.
5. CI: run evals on PRs, fail if below thresholds in evals/thresholds.yaml.

Plan first. Finish with an eval summary table.
```

---

## Phase 6 — Alerts, watchlist and polish

```
Phase 6: alerts and product polish.

1. alerts-mcp (8107) + Alert agent: natural language → AlertRule JSON (price cross, % move, RSI threshold,
   DMA cross, FII net sell > X cr, news about symbol). Validate rules with Pydantic.
2. Background monitor (ARQ, every 1 min in market hours) evaluating rules; publish hits to Redis Streams →
   FastAPI WebSocket /ws/alerts → React toast notifications.
3. Watchlist page with daily AI digest per stock (cached, generated after 16:30 IST).
4. JWT auth (signup/login), per-user rate limiting in Redis.
5. UI polish: dark mode, loading skeletons, error states, mobile layout.

Plan first.
```

---

## Phase 7 — Azure deployment

```
Phase 7: deploy to Azure. Follow README section 14.

1. Production Dockerfiles (multi-stage, non-root).
2. Terraform in infra/terraform/azure: resource group, ACR, Container Apps environment, apps for api, workers and
   each MCP server (internal ingress only for MCP), Container Apps Jobs for scheduled ingestion, Azure Database for
   PostgreSQL Flexible Server (pgvector enabled), Azure Cache for Redis, Key Vault, Log Analytics + App Insights,
   Static Web Apps for the frontend.
3. GitHub Actions deploy workflow: build → push to ACR → deploy staging → smoke test → manual approval → prod.
   Use OIDC federated credentials (no secrets in repo).
4. A docs/DEPLOYMENT.md with step-by-step commands and estimated monthly cost.

Plan first and tell me which values I need to provide.
```

---

## Handy follow-up prompts

- `Review the code in backend/app/agents for bugs, missing tests and CLAUDE.md rule violations. Fix what you find.`
- `Run the tests and fix failures. Don't change test expectations unless the test itself is wrong — explain if so.`
- `Explain how a request flows through the graph for "Analyse INFY", file by file. I'm learning LangGraph.`
- `Add a new agent: <name>. Follow the agent pattern in CLAUDE.md rule 5 and wire it into the supervisor plan.`
