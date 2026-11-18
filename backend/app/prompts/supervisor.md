Supervisor planning policy (deterministic — no LLM call).

The Supervisor turns the Router's intent into a plan of specialist agents using the
intent → agents table in `app/graph/plans.py`, then fans them out in parallel.

Rules:
1. Every specialist in the plan runs in parallel and must finish within its timeout.
2. Agents listed in the table but not registered in this build are skipped with a
   warning and recorded as `skipped` findings, so the report can list them as data gaps.
3. Stock intents without a resolved symbol are downgraded by the Router before planning.
4. The Supervisor never answers the question itself and never produces numbers.
