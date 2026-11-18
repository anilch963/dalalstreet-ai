# CLAUDE.md — DalalStreet AI

Project context and rules for Claude Code. Read this and `README.md` before every task.

## What we are building
A multi-agent Indian stock analysis platform (NSE/BSE, NIFTY 50, SENSEX, sector indices).
16 LangGraph agents + 1 background alert agent, MCP tool servers for all data access,
RAG over company filings, Redis for cache/memory/alerts, eval-gated CI.
`README.md` is the source of truth for architecture, agent list, folder structure and API.

## Tech stack (do not substitute without asking)
- Backend: Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2 (async) + Alembic, uv for deps
- Agents: LangGraph (latest), langchain-openai, langchain-mcp-adapters
- LLM: OpenAI API (`gpt-4o` for reasoning, `gpt-4o-mini` for specialists), `text-embedding-3-large`
- MCP servers: official `mcp` Python SDK (`FastMCP`), SSE transport
- Data: PostgreSQL 16 + pgvector, Redis Stack (redis-py async, RedisVL, langgraph-checkpoint-redis)
- Workers: ARQ (Redis-backed) + cron schedules in IST
- Indicators: pandas, pandas-ta
- Evals: pytest, RAGAS, DeepEval
- Frontend: React + Vite + TypeScript, TanStack Query, Tailwind, shadcn/ui, lightweight-charts, Recharts
- Infra: Docker, docker-compose, GitHub Actions, Azure Container Apps (Terraform later)

## Working rules
1. **Build in phases.** Only implement the phase asked for. At the end of each phase, list what was built, how to run it and what is stubbed.
2. **Plan first.** For any task touching more than 3 files, show a short plan and file list before writing code.
3. **Agents never call external APIs directly** — only through MCP tools.
4. **Never invent numbers.** Every agent returns a Pydantic structured output; numeric fields must come from tool results. LLM prompts must say this explicitly.
5. **Every agent** lives in `backend/app/agents/<name>.py`, has its prompt in `backend/app/prompts/<name>.md`, its schema in `backend/app/schemas/<name>.py`, and at least one unit test with mocked tools.
6. **Config via `pydantic-settings`** reading `.env`. Never hard-code keys. Keep `.env.example` updated.
7. **Async everywhere** in the backend (FastAPI, DB, Redis, httpx).
8. **Timezone:** all market logic uses `Asia/Kolkata`. Market hours 09:15–15:30 IST, Mon–Fri, respect NSE holidays (holiday list in `backend/app/data/nse_holidays.json`).
9. **Symbols:** internal canonical format is NSE symbol (`RELIANCE`); add `.NS`/`.BO` only inside the yfinance adapter.
10. **Data providers behind an interface** (`MarketDataProvider` protocol) so yfinance (dev) can be swapped for a broker API (Kite/Upstox) later.
11. **Compliance:** reports must never contain buy/sell/target-price recommendations. Always append the disclaimer: "For educational purposes only. Not investment advice."
12. **Tests:** `pytest -q` must pass before you say a phase is done. Mock OpenAI and network calls in unit tests.
13. **Code style:** ruff + black (line length 100), mypy-friendly type hints, ESLint + Prettier on the frontend.
14. **Don't** add new dependencies outside the stack above without explaining why.
15. Commit after each completed step with a clear conventional-commit message.

## Commands
- Start everything: `docker compose up --build`
- Backend tests: `cd backend && uv run pytest -q`
- Evals: `uv run pytest evals/ -v`
- Lint: `uv run ruff check . && uv run black --check .`
- Frontend: `cd frontend && npm run dev`

## Ports
API 8000 · Frontend 5173 · Redis 6379 / RedisInsight 8001 · Postgres 5432 · MCP servers 8101–8107
(market-data 8101, technicals 8102, flows 8103, news 8104, fundamentals 8105, filings 8106, alerts 8107)
