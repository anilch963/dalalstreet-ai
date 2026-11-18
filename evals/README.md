# Evals

Live evaluations of the agent system (real OpenAI calls, real market data), gated by
`thresholds.yaml`. CI runs them on pull requests when the `OPENAI_API_KEY` secret is set.

```bash
cd backend
uv sync --group evals --extra rerank      # RAGAS + cross-encoder reranker
uv run --no-sync pytest ../evals -v       # all suites; summary table at the end
uv run --no-sync pytest ../evals/test_router_eval.py -v   # one suite
uv run --no-sync python ../evals/backtest_signals.py      # technical-signal backtest
```

Results: `evals/results/latest.json` (metrics + per-case details), `evals/results/backtest.json`.
Postgres/Redis are simulated as unavailable unless `EVAL_USE_DB=1` / `EVAL_USE_REDIS=1`, so
the dev fallbacks are exercised without slow connection timeouts.

| Suite | Dataset | Metrics |
|---|---|---|
| Router | `datasets/router_golden.jsonl` — 121 labelled queries (built by `build_router_set.py`) | intent accuracy, symbol accuracy, sector/index/ambiguity accuracy, agent-plan precision/recall |
| Filings RAG | `datasets/rag_corpus.yaml` (SYNTHETIC company "KALPA") + `rag_qa.yaml` — 35 questions incl. 2 unanswerable | retrieval hit rate, answer correctness, citation accuracy, RAGAS faithfulness & context precision |
| Reports | `datasets/reports_golden.yaml` — 20 end-to-end queries | success, intent, required agents ok, numeric accuracy (guardrail), first-draft pass rate, compliance, latency, cost |
| Backtest | NIFTY 50, 3 years | forward 5d/20d returns and hit rates after 7 signals vs baseline |

**Why a synthetic corpus?** Expected answers must be verifiable; facts about a fictional
company can't be confused with (or go stale against) real filings. Its pages are short, so
the RAG eval scales chunks to 150 tokens to keep production's chunk-to-page ratio.

**Known limits:** the router set is template-generated and easier than real traffic — add
hard, ambiguous and multi-intent queries from production logs over time. Report metrics
depend on live data availability (e.g. no FII/DII data in dev).
