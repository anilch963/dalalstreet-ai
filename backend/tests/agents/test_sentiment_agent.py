from datetime import UTC, datetime

from app.agents import sentiment
from tests.agent_fakes import NEWS
from tests.agent_fakes import agent_deps as deps
from tests.agent_fakes import agent_inputs as inp


async def test_scores_are_aggregated_in_code() -> None:
    d, _, _ = deps()
    f = await sentiment.run(inp(), d)
    assert f.status == "ok" and f.output
    m = {x.name: x.value for x in f.metrics}
    # TCS news: idx0 (1d, +0.8), idx1 (2d, -0.4), idx2 (10d, +0.5) -> 7d 0.2, 30d 0.3
    assert m["sentiment_7d"] == 0.2 and m["sentiment_30d"] == 0.3
    assert m["headlines_7d"] == 2 and m["headlines_30d"] == 3
    assert f.output["label_7d"] == "positive"


def test_aggregate_and_labels() -> None:
    agg = sentiment.aggregate(NEWS, {0: 0.1, 1: 0.1, 2: 0.9, 3: -0.1}, datetime.now(UTC))
    assert agg["n_7d"] == 3 and agg["trend"] == "deteriorating"
    assert sentiment.label(None) == "no_data" and sentiment.label(-0.5) == "negative"
