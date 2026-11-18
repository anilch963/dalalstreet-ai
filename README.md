# DalalStreet AI

**Multi-agent AI research assistant for the Indian stock market (NSE/BSE).**

Ask about a stock, a sector or an index (NIFTY 50, SENSEX, BANK NIFTY) and DalalStreet AI
runs a team of specialist AI agents in parallel. They cover prices, technicals,
fundamentals, quarterly results, FII/DII flows, news sentiment, global macro, geopolitical
exposure and company filings. Their findings are combined into one cited report.

Before you see the report, a guardrail checks every number in it against the tool data
that produced it.

> **For educational purposes only. Not investment advice.**
> DalalStreet AI never gives buy/sell calls or target prices; every report carries this disclaimer.

---

## Contents

- [Features](#features)
- [How it works](#how-it-works)
- [The agents](#the-agents)
- [Tech stack](#tech-stack)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [API](#api)
- [Project structure](#project-structure)
- [Data ingestion schedule](#data-ingestion-schedule)
- [Testing and evals](#testing-and-evals)
- [Deployment (Azure)](#deployment-azure)
- [Design rules](#design-rules)
- [Roadmap](#roadmap)
- [Disclaimer](#disclaimer)

---

## Features

| Area | What you get |
|---|---|
| **AI stock analysis** | Streaming multi-agent report: price action, technicals, fundamentals, results, flows, news, macro, geo-risk, filings, plus a composite risk score |
| **Sector and index analysis** | Constituent breadth, leaders and laggards, sector news, index-level flows |
| **AI chat** | Free-form questions, routed to the right agents, with conversation memory |
| **Filings Q&A (RAG)** | Ask questions about annual reports and earnings-call transcripts; answers cite the page and section |
| **Market overview** | NIFTY 50 / SENSEX / BANK NIFTY tiles, market breadth, global markets (S&P 500, Nasdaq, Brent, gold, USD/INR) |
| **Charts** | Candlestick charts with indicators, sector heatmap, FII/DII daily and cumulative flows |
| **Results calendar** | Upcoming and recent quarterly results |
| **Watchlist and daily digests** | Save stocks; a short AI digest is generated after each trading day |
| **Price and indicator alerts** | Create alerts in plain English ("tell me when TCS falls below 3000"); they're checked every minute in market hours and pushed live to the browser |
| **Fact-checked output** | Each number is checked against tool results (±0.5%); advice language is blocked; failing drafts are revised (up to 2 times) |
| **Cost visibility** | Every response reports its token usage and an estimated LLM cost |
| **Accounts** | Sign-up and login (JWT, argon2), per-user rate limits |

The UI pages are Market Overview, Stock Detail (AI analysis and Filings Q&A tabs), AI Chat,
Sector Heatmap, FII/DII, Results Calendar, Watchlist and Login, with light and dark themes.

---

## How it works

```
 Browser (React)  ──SSE / REST / WebSocket──►  FastAPI
                                                  │
                                    LangGraph analysis graph
                                                  │
   router ─► supervisor ─┬─► market_data ─┐
   (intent)   (plan)     ├─► technical    │
                         ├─► fundamental  │   parallel fan-out
                         ├─► sector       ├─► risk_scorer ─► synthesizer ─► guardrail ─► report
                         ├─► india_news   │                     ▲              │
                         ├─► ...          │                     └── revise ────┘ (max 2)
                         └─► filings_rag ─┘
                                                  │ every data access is an MCP tool call
              ┌──────────┬──────────┬─────────────┼────────────┬──────────┬──────────┐
          market-data technicals   flows        news    fundamentals  filings    alerts
            :8101      :8102      :8103        :8104      :8105        :8106      :8107
              └──────────┴──────────┴─────── Postgres + pgvector · Redis Stack ──────┘
                                         yfinance · NSE CSVs · RSS feeds
```

1. **Router** classifies the request (stock, sector, index, filings question, chat) and pulls
   out the symbols.
2. **Supervisor** decides which specialists are needed and fans out to them in parallel
   using LangGraph `Send`.
3. **Specialists** call MCP tools in code and copy the numbers into structured `Metric`
   objects. The LLM is used only to interpret those numbers, never to produce them. Each
   specialist has a 20 s timeout and returns `ok`, `failed` or `skipped`, so one slow source
   doesn't block the report.
4. **Risk scorer** combines the findings into a weighted risk score. This step is
   deterministic.
5. **Synthesizer** (`gpt-4o`) writes the narrative and streams it token by token.
6. **Guardrail** fact-checks every number, blocks advice language, checks citation coverage
   and the disclaimer, and sends failing drafts back for revision.

---

## The agents

17 agents. Each one has its code in `backend/app/agents/<name>.py`, its prompt in
`backend/app/prompts/<name>.md`, its output schema in `backend/app/schemas/<name>.py`, and
unit tests with mocked tools.

| Agent | Role |
|---|---|
| `router` | Intent and symbol extraction |
| `supervisor` | Picks which specialists run (deterministic) |
| `market_data` | Quote, returns, 52-week range, volume vs average |
| `technical` | RSI, MACD, EMAs, Supertrend, Bollinger Bands, ATR, support and resistance |
| `fundamental` | Valuation, profitability, balance sheet |
| `quarterly_results` | Revenue, profit and margin trends, year on year and quarter on quarter |
| `sector` | Sector breadth, leaders and laggards, relative strength |
| `india_news` | Recent company and sector headlines (picked by index, with citations) |
| `sentiment` | News sentiment |
| `fii_dii_flow` | Institutional flow trends |
| `global_macro` | US markets, crude, gold, USD/INR, US 10-year yield |
| `geo_risk` | Geopolitical and export exposure (YAML exposure map) |
| `filings_rag` | Answers grounded in annual reports and transcripts |
| `risk_scorer` | Composite risk score (deterministic) |
| `synthesizer` | Final narrative report |
| `guardrail` | Numeric fact-check, compliance, citations |
| `alert` / `digest` | Natural-language alert parsing; daily watchlist digests |

---

## Tech stack

### Backend (Python 3.12, managed with `uv`)

| Tech | Used for |
|---|---|
| **FastAPI** + **Uvicorn** | REST API, SSE streaming for analysis and chat, WebSocket alerts (`/ws/alerts`) |
| **Pydantic v2** | Every agent output, API schema and data model |
| **pydantic-settings** | All configuration, read from `.env` |
| **SQLAlchemy 2 (async)** + **asyncpg** | Postgres access |
| **Alembic** | Migrations (0001 base tables, 0002 results calendar, 0003 filings RAG with pgvector) |
| **redis-py (async)** | Cache, rate limits, alert state and streams, digest cache |
| **httpx** | Async HTTP for news RSS, NSE CSVs and filings downloads |
| **PyJWT** + **pwdlib[argon2]** + **email-validator** | Authentication |
| **prometheus-client** | `/metrics` |
| **tzdata** | `Asia/Kolkata` market hours and the NSE holiday calendar |
| **PyYAML** | Geo-risk exposure map, filings manifest, eval datasets |

### AI and agents

| Tech | Used for |
|---|---|
| **LangGraph** | The analysis graph: fan-out, revision loop, checkpoints |
| **langchain-openai** | OpenAI chat and embedding clients |
| **OpenAI `gpt-4o`** | Synthesizer (reasoning, narrative) |
| **OpenAI `gpt-4o-mini`** | Specialist interpretation, alert parsing |
| **`text-embedding-3-large`** (1536 dims) | Filings RAG embeddings |
| **`text-embedding-3-small`** | Semantic-cache embeddings |
| **langgraph-checkpoint-redis** | Conversation memory (falls back to in-memory) |
| **LangSmith** (optional) | Tracing |

### MCP tool layer

| Tech | Used for |
|---|---|
| **`mcp` SDK (FastMCP, SSE transport)** | 7 tool servers on ports 8101–8107 |
| **langchain-mcp-adapters** | Agents call the MCP tools over persistent sessions that reconnect on failure |

### Market data and analytics

| Tech | Used for |
|---|---|
| **yfinance** | Current data source, behind the `MarketDataProvider` protocol so it can be swapped for a broker API (Angel One, Upstox, Fyers, Kite) |
| **pandas** / **pandas-ta** | Time series and technical indicators |
| **feedparser** | Indian business news RSS |
| NSE CSVs | FII/DII flows and index constituents |

### RAG over company filings

| Tech | Used for |
|---|---|
| **PyMuPDF** | PDF parsing; chunks of about 800 tokens with 100 tokens of overlap, tables kept whole |
| **pgvector** | Vector search (HNSW, cosine) |
| **Postgres full-text search** | Keyword search, merged with the vector results by rank fusion (RRF) |
| **sentence-transformers** + `BAAI/bge-reranker-base` (optional `rerank` extra) | Cross-encoder reranking in a separate process |
| **RedisVL** | Semantic cache for repeated questions |

### Data stores and background work

| Tech | Used for |
|---|---|
| **PostgreSQL 16 + pgvector** | All persistent data plus the filings vectors |
| **Redis Stack** (RediSearch + RedisJSON) | Cache (in-process L1 cache plus circuit breaker), checkpoints, semantic cache, rate limits, alert streams |
| **ARQ** | Redis-backed worker with cron schedules in IST |

### Frontend

| Tech | Used for |
|---|---|
| **React + Vite + TypeScript** | Single-page app |
| **TanStack Query** | Data fetching and caching |
| **Tailwind CSS** + **shadcn/ui** | UI components, light and dark themes |
| **lightweight-charts** | Candlestick and price charts |
| **Recharts** | Sector treemap, FII/DII charts, breadth bar |
| **sonner** | Live alert toasts |
| **ESLint** + **Prettier** | Lint and formatting |

### Quality, infrastructure and deployment

| Tech | Used for |
|---|---|
| **pytest** + **pytest-asyncio** | Unit tests with mocked OpenAI and network calls |
| **ruff** + **black** (line length 100) + **mypy** | Lint, formatting, types |
| **RAGAS** | RAG faithfulness and context-precision evals |
| **Docker** (multi-stage, non-root) + **docker-compose** | Local stack and production images |
| **GitHub Actions** | CI, eval gate, deploy pipeline, Terraform |
| **Terraform** (azurerm, AzAPI) | Azure infrastructure as code |
| **Azure** | Container Apps and Jobs, PostgreSQL Flexible Server, Managed Redis, Container Registry, Key Vault, Log Analytics, Application Insights, Static Web Apps, Azure Files |
| **GitHub OIDC** | Passwordless Azure login from CI |

---

## Quick start

### Option A: Docker (everything, one command)

```bash
cp .env.example .env          # then set OPENAI_API_KEY (and JWT_SECRET)
docker compose up --build
```

This starts 12 services: Postgres, Redis Stack, the API, the worker, 7 MCP servers and the
frontend. On start-up the API runs migrations and seeds the NIFTY 50 symbol list.

| Service | URL / port |
|---|---|
| Frontend | http://localhost:5173 |
| API (OpenAPI docs at `/docs`) | http://localhost:8000 |
| RedisInsight | http://localhost:8001 |
| Postgres | 5432 |
| Redis | 6379 |
| MCP servers | 8101–8107 |

Load some data:

```bash
docker compose exec api python -m app.scripts.ingest prices         # ~2 years of OHLCV
docker compose exec api python -m app.scripts.ingest fundamentals
docker compose exec api python -m app.scripts.ingest news
docker compose exec api python -m app.scripts.ingest fii-dii        # or: fii-dii --csv file.csv
docker compose exec api python -m app.scripts.ingest_filings        # PDFs listed in data/filings/manifest.yaml
```

### Option B: Without Docker (no Postgres or Redis)

Live analysis, quotes, charts and chat still work. Features that need the database
(accounts, watchlists, alerts) return `503`.

```bash
# backend (Python 3.12 + uv)
cd backend
uv sync                                   # add --extra rerank for the cross-encoder (~1 GB)
export CHECKPOINTER=memory FILINGS_STORE=local RERANK_ENABLED=false
for s in market_data technicals flows news fundamentals filings alerts; do
  uv run python -m mcp_servers.$s &      # MCP servers on 8101-8107
done
uv run uvicorn app.main:app --port 8000

# frontend
cd frontend && npm install && npm run dev  # http://localhost:5173
```

---

## Configuration

All settings come from `.env`, read by `pydantic-settings`. `.env.example` lists every
setting. The important ones:

| Variable | Purpose |
|---|---|
| `OPENAI_API_KEY` | Required for the agents and embeddings |
| `DATABASE_URL`, `REDIS_URL` | Data stores |
| `JWT_SECRET` | Required in staging and prod |
| `MCP_SERVERS` | JSON map of MCP server name → SSE URL |
| `MARKET_DATA_PROVIDER` | `yfinance` (default) |
| `CHECKPOINTER` | `redis` or `memory` |
| `FILINGS_STORE` | `postgres` or `local` |
| `RERANK_ENABLED` | Cross-encoder reranking (needs the `rerank` extra and ~1.5 GB RAM) |
| `LANGSMITH_TRACING`, `LANGSMITH_API_KEY` | Optional tracing |
| `WORKER_CRON_JOBS` | Limit which ARQ crons the worker runs (used on Azure) |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | Azure telemetry (needs the `azure` extra) |
| `VITE_API_BASE_URL` | Frontend → API base URL |

---

## API

Interactive docs are at `http://localhost:8000/docs`. All routes are under `/api/v1`
except `/health`, `/metrics` and `/ws/alerts`.

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Liveness and dependency status |
| GET | `/metrics` | Prometheus metrics |
| POST | `/analyze/stock` | Multi-agent stock report (SSE stream) |
| POST | `/analyze/sector` | Sector report (SSE) |
| POST | `/analyze/index` | Index report (SSE) |
| POST | `/chat` | Conversational analysis (SSE, with memory) |
| POST | `/filings/ask` | Cited Q&A over filings (SSE) |
| GET | `/filings/documents`, `/filings/documents/{id}/file` | Ingested filings and PDFs |
| GET | `/stocks/{symbol}/quote`, `/stocks/{symbol}/ohlcv` | Quote and price history |
| GET | `/symbols/search?q=` | Symbol search |
| GET | `/market/overview` | Indices, breadth, global markets |
| GET | `/flows/fii-dii` | FII/DII flows |
| GET | `/results/calendar` | Quarterly results calendar |
| GET | `/sectors/heatmap` | Sector performance |
| POST/GET | `/auth/signup`, `/auth/login`, `/auth/me` | Accounts |
| GET/POST/DELETE | `/watchlist`, `/watchlist/items[/{symbol}]` | Watchlist |
| POST/GET/DELETE | `/alerts[/{id}]` | Create an alert in natural language, list alerts, delete one |
| WS | `/ws/alerts?token=` | Live alert notifications |

An SSE analysis stream sends these events in order:
1. `run_started`
2. `routed`
3. `plan`
4. `agent_started` / `agent_finished` for each agent
5. `token` events (the streamed narrative)
6. `report` (the structured report with its guardrail result)
7. `done` (token usage and estimated cost)

---

## Project structure

```
.
├── backend/
│   ├── app/
│   │   ├── agents/          # 17 agents (one file each)
│   │   ├── prompts/         # one prompt .md per agent
│   │   ├── schemas/         # Pydantic output schema per agent
│   │   ├── graph/           # LangGraph state, nodes, builder
│   │   ├── api/routes/      # FastAPI routers
│   │   ├── providers/       # MarketDataProvider protocol + yfinance adapter + cache
│   │   ├── rag/             # parsing, chunking, embeddings, hybrid search, reranker
│   │   ├── ingest/          # prices, FII/DII, news, fundamentals ingestion
│   │   ├── alerts/          # alert evaluator, monitor, Redis Streams bus
│   │   ├── analytics/       # indicators, risk metrics
│   │   ├── services/        # MCP toolbox, cache, digest cache, rate limiting
│   │   ├── models/ db/ repositories/   # SQLAlchemy models and data access
│   │   ├── workers/         # ARQ worker + IST cron schedules
│   │   ├── scripts/         # seed_symbols, ingest, ingest_filings, demo_mcp
│   │   └── data/            # NIFTY 50 list, NSE holidays, symbol aliases, geo exposure
│   ├── mcp_servers/         # 7 FastMCP servers (market_data, technicals, flows, news,
│   │                        #   fundamentals, filings, alerts)
│   ├── alembic/             # migrations
│   └── tests/               # unit tests (mocked OpenAI and network)
├── frontend/src/            # React app: pages/, components/, hooks/, lib/
├── evals/                   # router, RAG and end-to-end report evals + thresholds.yaml
├── data/filings/            # filings manifest (PDFs are git-ignored)
├── infra/
│   ├── terraform/azure/     # Azure infrastructure (staging / prod)
│   └── scripts/             # bootstrap, deploy, smoke test
├── docs/DEPLOYMENT.md       # Azure deployment guide + cost estimate
├── .github/workflows/       # ci.yml, deploy.yml, terraform.yml
└── docker-compose.yml
```

---

## Data ingestion schedule

All times are IST. The jobs skip weekends and NSE holidays (`backend/app/data/nse_holidays.json`).

| Job | When | Source |
|---|---|---|
| Prices (OHLCV) | 16:00 Mon–Fri | yfinance |
| FII/DII flows | 18:30 Mon–Fri | NSE (CSV import fallback) |
| News | Every 10 minutes | RSS feeds |
| Fundamentals | 07:30 Mon–Fri | yfinance |
| Alert monitor | Every minute, 09:15–15:30 | Live quotes |
| Watchlist digests | 16:35 Mon–Fri | Agents via MCP |

To run any job once: `python -m app.scripts.ingest {prices|fii-dii|news|fundamentals|digests}`.

---

## Testing and evals

```bash
cd backend
uv run pytest -q                                   # unit tests (no network, no OpenAI)
uv run ruff check . && uv run black --check .      # lint
uv sync --group evals --extra rerank
uv run --no-sync pytest ../evals -v                # live evals (need OPENAI_API_KEY)
uv run --no-sync python ../evals/backtest_signals.py
```

The eval suites are gated by `evals/thresholds.yaml`. CI runs them on pull requests when the
`OPENAI_API_KEY` secret is set.

| Suite | Measures | Last result |
|---|---|---|
| Router (121 golden rows) | Intent, symbol and agent selection accuracy | 1.000 on all metrics |
| RAG (35 questions, synthetic corpus) | Retrieval hit rate, answer correctness, citation accuracy, RAGAS faithfulness and context precision | Hit, answer and citation: 1.000 · faithfulness ≈ 0.87–0.92 · context precision 0.64–0.77 (threshold 0.70; needs the reranker) |
| End-to-end reports (20) | Success, intent, required agents, numeric accuracy, compliance, first-draft pass rate, latency, cost | Numeric accuracy 1.000 · compliance 1.000 · ~16 s per report · ~$0.017 per report |

The technical-signal backtest is historical and in-sample, with no trading costs:
RSI(14) crossing below 30 gave a +1.52% average 20-day forward return, against a −0.05%
baseline across NIFTY 50 over 3 years.

---

## Deployment (Azure)

Production runs on **Azure Container Apps**. The API is public; the 7 MCP servers have
internal-only ingress. Ingestion runs as Container Apps Jobs.

The rest of the stack is PostgreSQL Flexible Server with pgvector, Azure Managed Redis,
Key Vault, Application Insights and Static Web Apps, all provisioned with Terraform.

GitHub Actions deploys in this order, and authenticates with OIDC, so no secrets are stored
in the repo:

```
test → build → deploy staging → smoke test → manual approval → promote image → deploy prod → smoke test
```

See **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)** for step-by-step setup, the values you need
to provide, and the estimated monthly cost.

---

## Design rules

- **Agents never call external APIs directly.** All data access goes through MCP tools.
- **Never invent numbers.** Numeric fields are copied from tool results in code, and the
  guardrail verifies each one.
- **Async everywhere** in the backend: FastAPI, database, Redis, httpx.
- **Market time is `Asia/Kolkata`.** Trading hours are 09:15–15:30 Mon–Fri, excluding NSE
  holidays.
- **Canonical symbols are NSE codes** (`RELIANCE`). Exchange suffixes like `.NS` or `.BO`
  exist only inside the yfinance adapter.
- **Data providers sit behind an interface**, so yfinance can be replaced by a broker API.
- **Compliance:** no buy/sell recommendations or target prices; the disclaimer is always
  appended.

The full contributor rules are in [CLAUDE.md](CLAUDE.md).

---

## Roadmap

- Broker data adapters (Angel One SmartAPI, Upstox, Fyers) behind `MarketDataProvider`
- Live tick streaming over a broker WebSocket, feeding tick-driven alerts and live UI prices
- Reranker enabled in production (larger MCP container) to lift RAG context precision

---

## Disclaimer

DalalStreet AI is an educational and research project. Its output is generated by AI from
public and delayed market data, and may be incomplete or wrong. It is **not** investment
advice and does not recommend buying or selling any security. Do your own research or consult
a SEBI-registered investment adviser before making investment decisions.

**For educational purposes only. Not investment advice.**






Here's everything the project uses 

## Backend (Python 3.12, managed with `uv`)

| Tech | Used for |
|---|---|
| **FastAPI** + **Uvicorn** | REST API, SSE streaming for analysis and chat, WebSocket alerts (`/ws/alerts`) |
| **Pydantic v2** | Every agent output, API schema and data model (`Quote`, `Bar`, `Finding`, reports) |
| **pydantic-settings** | All config read from `.env` (keys, URLs, thresholds, feature switches) |
| **SQLAlchemy 2 (async)** + **asyncpg** | Postgres access: users, watchlists, OHLCV, FII/DII, news, results, alerts, filings |
| **Alembic** | Database migrations (0001 base tables, 0002 results calendar, 0003 filings RAG with pgvector) |
| **redis-py (async)** | Cache, rate limits, alert state, alert Redis Streams, digest cache |
| **httpx** | Async HTTP for news RSS, NSE CSVs and filings downloads (honest user agent) |
| **PyJWT** + **pwdlib[argon2]** + **email-validator** | Login and signup: JWT tokens, argon2 password hashing |
| **prometheus-client** | `/metrics` endpoint |
| **tzdata** | `Asia/Kolkata` timezone on Windows; drives market hours and the NSE holiday calendar |
| **PyYAML** | Geo-risk exposure map, filings manifest, eval datasets |

## AI / agents

| Tech | Used for |
|---|---|
| **LangGraph** | The analysis graph: router → supervisor → parallel specialists → risk scorer → synthesizer → guardrail (revision loop, at most 2) |
| **langchain-openai** | OpenAI chat and embedding clients |
| **OpenAI `gpt-4o`** | Reasoning: synthesizer and supervisor-level narrative |
| **OpenAI `gpt-4o-mini`** | The specialist agents' interpretation step and alert natural-language parsing |
| **OpenAI `text-embedding-3-large`** (1536 dims) | Filings RAG embeddings |
| **`text-embedding-3-small`** | Semantic-cache embeddings |
| **langgraph-checkpoint-redis** | Conversation memory and checkpoints (falls back to in-memory) |
| **LangSmith** (optional) | Tracing, switched on via env |

The 17 agents:
- Routing and planning: router, supervisor
- Data specialists: market_data, technical, fundamental, quarterly_results, sector, india_news, sentiment, fii_dii_flow, global_macro, geo_risk, filings_rag
- Quality and output: risk_scorer, synthesizer, guardrail
- Background: alert, digest

## MCP tool layer

| Tech | Used for |
|---|---|
| **`mcp` SDK (FastMCP, SSE transport)** | 7 tool servers: market-data 8101, technicals 8102, flows 8103, news 8104, fundamentals 8105, filings 8106, alerts 8107 |
| **langchain-mcp-adapters** | Lets agents call the MCP tools (persistent sessions, reconnect on failure) |

Agents never call external APIs directly; everything goes through these servers.

## Market data and analytics

| Tech | Used for |
|---|---|
| **yfinance** | Current data source: quotes, OHLCV, indices, global markets, fundamentals. Sits behind the `MarketDataProvider` protocol so it can be swapped. |
| **pandas** | Time series |
| **pandas-ta** | RSI, MACD, EMA, Supertrend, Bollinger Bands, ATR and other indicators |
| **feedparser** | Indian business news RSS feeds |
| NSE CSVs | FII/DII flows and index constituents (CSV import fallback) |

## RAG over company filings

| Tech | Used for |
|---|---|
| **PyMuPDF** | PDF parsing; chunks of about 800 tokens, tables kept whole |
| **pgvector** (Postgres extension + Python package) | Vector search with an HNSW cosine index |
| **Postgres full-text search** | Keyword half of hybrid search, merged with the vector results by rank fusion (RRF) |
| **sentence-transformers** + `BAAI/bge-reranker-base` (optional `rerank` extra) | Cross-encoder reranking in a separate process; skipped when busy or slow |
| **RedisVL** | Semantic cache for repeated filings questions |

## Data stores

| Tech | Used for |
|---|---|
| **PostgreSQL 16 + pgvector** | All persistent data plus the filings vectors |
| **Redis Stack** (RediSearch + RedisJSON) | Cache (with an in-process L1 cache and circuit breaker), checkpoints, semantic cache, rate limits, alert streams |

## Background work

| Tech | Used for |
|---|---|
| **ARQ** (Redis-backed) | Cron jobs in IST: prices 16:00, FII/DII 18:30, news every 10 min, fundamentals 07:30, alert monitor every minute in market hours, digests 16:35 |
| `app.scripts.ingest` CLI | One-off runs; also the entry point for the Azure Container Apps Jobs |

## Frontend

| Tech | Used for |
|---|---|
| **React + Vite + TypeScript** | Single-page app: Market Overview, Stock Detail, AI Chat, Sector Heatmap, FII/DII, Results Calendar, Watchlist, Login |
| **TanStack Query** | API data fetching and caching |
| **Tailwind CSS** + **shadcn/ui** (Radix, class-variance-authority, lucide-react) | UI components, light/dark theme |
| **lightweight-charts** | Candlestick and price charts |
| **Recharts** | Sector treemap, FII/DII bars plus cumulative line, breadth bar |
| **sonner** | Alert toasts |
| **ESLint + Prettier** | Lint and formatting |

## Quality and evals

| Tech | Used for |
|---|---|
| **pytest** + **pytest-asyncio** | 196 unit tests with mocked OpenAI and network calls |
| **ruff** + **black** (line length 100), **mypy** | Lint, formatting, type checks |
| **RAGAS** | RAG faithfulness and context-precision evals |
| Custom eval suites | Router golden set (121 rows), RAG Q&A (35 questions), 20 end-to-end reports, numeric fact-check accuracy, compliance |
| `backtest_signals.py` | Historical check of the technical signals |

**DeepEval** is listed in CLAUDE.md, but I haven't used it; RAGAS plus the custom metrics cover those evals.

## Infrastructure and deployment

| Tech | Used for |
|---|---|
| **Docker** (multi-stage, non-root) + **docker-compose** | 12-service local stack; production images |
| **nginx-unprivileged** | Optional frontend container (the `prod` target) |
| **GitHub Actions** | CI (lint, tests, eval gate), Deploy (staging → smoke test → approval → prod), Terraform (plan on PRs, manual apply) |
| **Terraform** (azurerm, AzAPI, random, time providers) | All Azure infrastructure as code |
| **Azure Container Apps** | API (public), worker, 7 MCP servers (internal only) |
| **Azure Container Apps Jobs** | Scheduled ingestion, database migration, filings ingest |
| **Azure Database for PostgreSQL Flexible Server** | Production Postgres with pgvector |
| **Azure Managed Redis** | Production Redis with RediSearch and RedisJSON |
| **Azure Container Registry** | Docker images (one registry per environment) |
| **Azure Key Vault** | All production secrets |
| **Log Analytics + Application Insights** (`azure-monitor-opentelemetry`) | Logs, traces, failures |
| **Azure Static Web Apps** | Hosts the React build |
| **Azure Files** | Filings PDFs shared between containers |
| **GitHub OIDC** | Passwordless Azure login from Actions; no secrets in the repo |

## Ports

| Service | Port |
|---|---|
| API | 8000 |
| Frontend | 5173 |
| Redis | 6379 |
| RedisInsight | 8001 |
| Postgres | 5432 |
| MCP servers | 8101–8107 |
