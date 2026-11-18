from app.agents.base import AgentDeps
from app.agents.digest import generate, keep_verified, trend_label
from app.schemas.digest import DigestLLM
from tests.agent_fakes import FakeLLM, FakeToolbox, market_handlers


async def test_digest_drops_bullets_with_unverified_numbers() -> None:
    tb = FakeToolbox(market_handlers())
    quote = await tb.call("get_quote", {"symbol": "TCS"})
    llm = FakeLLM(
        structured={
            "DigestLLM": DigestLLM(
                headline="TCS edged higher today.",
                bullets=[
                    f"Closed at ₹{quote['price']:,.2f}, up 0.123%.",
                    "Target of ₹99,999 reached.",
                ],
                tone="positive",
            )
        }
    )
    d = await generate("TCS", AgentDeps(toolbox=tb, llm=llm))
    assert d.symbol == "TCS" and d.price == quote["price"]
    assert len(d.bullets) == 1 and d.dropped_bullets == 1  # the invented ₹99,999 bullet
    assert d.news and d.news[0].url.startswith("https://") and d.rsi14 is not None
    assert d.disclaimer.startswith("For educational purposes")


def test_keep_verified_and_trend_label() -> None:
    kept, dropped = keep_verified(["RSI 55.5", "RSI 12.3"], {"x": {"rsi14": 55.5}})
    assert kept == ["RSI 55.5"] and dropped == 1
    assert (
        trend_label({"signals": {"ema20_above_ema50": True}, "supertrend_direction": "up"})
        == "uptrend"
    )
    assert trend_label({}) is None
