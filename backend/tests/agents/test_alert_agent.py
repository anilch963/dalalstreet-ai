import uuid
from typing import Any

from app.agents import alert
from app.agents.base import AgentDeps
from app.schemas.alert_agent import AlertParseLLM
from tests.agent_fakes import FakeLLM, FakeToolbox, market_handlers


def deps(
    parse: AlertParseLLM, saved: dict[str, Any] | None = None
) -> tuple[AgentDeps, FakeToolbox]:
    handlers = market_handlers()
    handlers["create_alert"] = lambda user_id, rule: {"id": 42, "user_id": user_id, "rule": rule}
    if saved is not None:
        handlers["create_alert"] = saved
    tb = FakeToolbox(handlers)
    return AgentDeps(toolbox=tb, llm=FakeLLM(structured={"AlertParseLLM": parse})), tb


def q(text: str, user: str | None = None) -> dict[str, Any]:
    return {"query": text, "intent": "alert_setup", "entities": {}, "user_id": user}


async def test_creates_validated_rule_for_logged_in_user() -> None:
    p = AlertParseLLM(
        understood=True,
        type="price_cross",
        company="infosys",
        level=1600,
        direction="above",
        description="Infosys crosses above ₹1,600",
    )
    d, tb = deps(p)
    uid = str(uuid.uuid4())
    f = await alert.run(q("Alert me when Infosys crosses 1600", uid), d)
    assert f.status == "ok" and f.output and f.output["status"] == "created"
    assert f.output["alert_id"] == 42
    sent = tb.called("create_alert")[0]
    assert sent["user_id"] == uid and sent["rule"]["condition"]["symbol"] == "INFY"


async def test_anonymous_user_gets_rule_but_needs_login() -> None:
    p = AlertParseLLM(
        understood=True,
        type="pct_move",
        company="TCS",
        threshold_pct=5,
        direction="below",
        description="TCS falls 5%",
    )
    d, tb = deps(p)
    f = await alert.run(q("tell me if TCS falls 5%"), d)
    assert f.output and f.output["status"] == "needs_login"
    assert f.output["rule"]["condition"]["direction"] == "down"  # below -> down for % moves
    assert not tb.called("create_alert")


async def test_missing_or_invalid_details_ask_for_clarification() -> None:
    d, _ = deps(AlertParseLLM(understood=False, clarification="Which stock?"))
    f = await alert.run(q("alert me"), d)
    assert f.output and f.output["status"] == "needs_clarification"
    assert f.output["summary"] == "Which stock?"
    bad = AlertParseLLM(understood=True, type="rsi", company="TCS", level=250, direction="above")
    d, tb = deps(bad)
    f = await alert.run(q("TCS RSI above 250", "u"), d)
    assert f.output and f.output["status"] == "needs_clarification" and f.output["errors"]
    assert not tb.called("create_alert")
    unknown = AlertParseLLM(understood=True, type="news", company="Zzyzx Widgets")
    d, _ = deps(unknown)
    f = await alert.run(q("news on Zzyzx Widgets", "u"), d)
    assert "couldn't find" in f.output["summary"]  # type: ignore[index]
