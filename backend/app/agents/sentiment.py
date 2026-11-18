"""Sentiment agent: the LLM scores headlines -1..+1; 7d/30d aggregation happens in code."""

from datetime import UTC, datetime, timedelta
from statistics import mean
from typing import Any

from app.agents.base import AgentDeps, compact, interpret, metric, numbered_headlines
from app.agents.india_news import gather
from app.schemas.common import Finding
from app.schemas.sentiment import SentimentAnalysis, SentimentScoresLLM

NAME = "sentiment"
THRESHOLD = 0.15
SCORER = "llm_sentiment_scoring"


def label(avg: float | None) -> str:
    if avg is None:
        return "no_data"
    return "positive" if avg >= THRESHOLD else "negative" if avg <= -THRESHOLD else "neutral"


def _ts(item: dict[str, Any]) -> datetime | None:
    v = item.get("published_at")
    if not v:
        return None
    dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def aggregate(
    items: list[dict[str, Any]], scores: dict[int, float], now: datetime
) -> dict[str, Any]:
    def window(days: int) -> list[float]:
        cutoff = now - timedelta(days=days)
        out = []
        for i, s in scores.items():
            ts = _ts(items[i])
            if ts is None or ts >= cutoff:
                out.append(s)
        return out

    w7, w30 = window(7), window(30)
    avg7 = round(mean(w7), 3) if w7 else None
    avg30 = round(mean(w30), 3) if w30 else None
    trend = "unclear"
    if avg7 is not None and avg30 is not None and len(w7) >= 3:
        diff = avg7 - avg30
        trend = "improving" if diff > 0.1 else "deteriorating" if diff < -0.1 else "stable"

    def share(pred: Any) -> float | None:
        return round(sum(1 for s in w30 if pred(s)) / len(w30) * 100, 1) if w30 else None

    return {
        "avg_7d": avg7,
        "avg_30d": avg30,
        "n_7d": len(w7),
        "n_30d": len(w30),
        "positive_share_30d": share(lambda s: s >= THRESHOLD),
        "negative_share_30d": share(lambda s: s <= -THRESHOLD),
        "trend": trend,
    }


async def run(inputs: dict[str, Any], deps: AgentDeps) -> Finding:
    ent = inputs["entities"]
    subject = ", ".join(ent.get("symbols") or []) or ent.get("sector") or "Indian market"
    evidence: dict[str, Any] = {}
    items = (await gather(ent, deps, evidence, days=30, limit=40))[:40]
    if not items:
        return Finding(
            agent=NAME,
            status="failed",
            reason="no news to score in the last 30 days",
            evidence=evidence,
        )
    llm = await interpret(
        deps,
        NAME,
        SentimentScoresLLM,
        inputs["query"],
        {"subject": subject, "headlines": numbered_headlines(items)},
        16000,
    )
    scores = {s.index: s.score for s in llm.scores if 0 <= s.index < len(items)}
    agg = aggregate(items, scores, datetime.now(UTC))
    evidence["sentiment_scores"] = {"scores": scores, **agg}
    analysis = SentimentAnalysis(
        subject=subject,
        label_7d=label(agg["avg_7d"]),  # type: ignore[arg-type]
        label_30d=label(agg["avg_30d"]),  # type: ignore[arg-type]
        trend=agg["trend"],
        summary=llm.summary,
    )
    metrics = compact(
        [
            metric("sentiment_7d", agg["avg_7d"], SCORER, "score -1..1"),
            metric("sentiment_30d", agg["avg_30d"], SCORER, "score -1..1"),
            metric("headlines_7d", agg["n_7d"], SCORER),
            metric("headlines_30d", agg["n_30d"], SCORER),
            metric("positive_share_30d", agg["positive_share_30d"], SCORER, "%"),
            metric("negative_share_30d", agg["negative_share_30d"], SCORER, "%"),
        ]
    )
    return Finding(
        agent=NAME,
        status="ok",
        output=analysis.model_dump(mode="json"),
        metrics=metrics,
        evidence=evidence,
    )
