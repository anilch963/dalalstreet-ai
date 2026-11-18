from app.agents.supervisor import build_plan, supervisor_node
from app.graph.plans import PLANS
from app.schemas.common import Intent


def test_every_intent_has_a_plan() -> None:
    assert set(PLANS) == set(Intent)


def test_plan_keeps_table_order_and_skips_unregistered() -> None:
    out = build_plan(Intent.STOCK_DEEP_DIVE, registered={"technical", "market_data"})
    assert out.plan == ["market_data", "technical"]
    assert "fundamental" in out.skipped and "market_data" not in out.skipped


def test_node_records_skipped_agents_as_findings() -> None:
    update = supervisor_node({"intent": "stock_technical"}, ["market_data"])
    assert update["plan"] == ["market_data"]
    assert update["findings"]["technical"]["status"] == "skipped"
