"""Auth, rate limiting, watchlist + digests, alerts REST/WebSocket, alerts-mcp."""

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.alerts.bus import InMemoryAlertBus
from app.schemas.alert import AlertHit
from app.schemas.alert_agent import AlertParseLLM
from app.schemas.digest import Digest
from app.services.cache import RedisCache
from app.services.digest_cache import DigestCache
from app.services.ratelimit import RateLimiter
from tests.agent_fakes import FakeLLM, FakeToolbox, market_handlers
from tests.fakes import FakeRedis, structured
from tests.user_fakes import InMemoryUserStore


@pytest.fixture
def app_client(client: TestClient) -> TestClient:
    from app.agents.base import AgentDeps

    st = client.app.state  # type: ignore[attr-defined]
    st.user_store = InMemoryUserStore()
    redis = FakeRedis()
    st.rate_limiter = RateLimiter(redis)
    st.alert_bus = InMemoryAlertBus()
    st.digest_cache = DigestCache(redis, 3600)
    store = st.user_store

    async def create_alert(user_id: str, rule: dict[str, Any]) -> dict[str, Any]:
        from app.schemas.alert import AlertRuleSpec

        rec = await store.create_alert(uuid.UUID(user_id), AlertRuleSpec.model_validate(rule))
        return rec.model_dump(mode="json")

    async def list_alerts(user_id: str) -> list[dict[str, Any]]:
        return [a.model_dump(mode="json") for a in await store.list_alerts(uuid.UUID(user_id))]

    async def delete_alert(user_id: str, alert_id: int) -> dict[str, bool]:
        return {"deleted": await store.delete_alert(uuid.UUID(user_id), alert_id)}

    handlers = market_handlers(
        create_alert=create_alert, list_alerts=list_alerts, delete_alert=delete_alert
    )
    st.toolbox = FakeToolbox(handlers)
    parse = AlertParseLLM(
        understood=True,
        type="price_cross",
        company="TCS",
        level=4000,
        direction="above",
        description="TCS crosses above ₹4,000",
    )
    st.agent_deps = AgentDeps(toolbox=st.toolbox, llm=FakeLLM(structured={"AlertParseLLM": parse}))
    return client


def signup(c: TestClient, email: str = "a@example.com") -> dict[str, str]:
    r = c.post(
        "/api/v1/auth/signup", json={"email": email, "password": "s3cret-pass", "full_name": "A"}
    )
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_signup_login_me_and_errors(app_client: TestClient) -> None:
    h = signup(app_client)
    assert app_client.get("/api/v1/auth/me", headers=h).json()["email"] == "a@example.com"
    assert (
        app_client.post(
            "/api/v1/auth/signup", json={"email": "A@example.com", "password": "s3cret-pass"}
        ).status_code
        == 409
    )
    ok = app_client.post(
        "/api/v1/auth/login", json={"email": "a@example.com", "password": "s3cret-pass"}
    )
    assert ok.status_code == 200 and ok.json()["token_type"] == "bearer"
    assert (
        app_client.post(
            "/api/v1/auth/login", json={"email": "a@example.com", "password": "wrong"}
        ).status_code
        == 401
    )
    assert app_client.get("/api/v1/auth/me").status_code == 401
    bad = {"Authorization": "Bearer not-a-jwt"}
    assert app_client.get("/api/v1/auth/me", headers=bad).status_code == 401
    assert (
        app_client.post(
            "/api/v1/auth/signup", json={"email": "x@example.com", "password": "short"}
        ).status_code
        == 422
    )


def test_rate_limit_per_identity(app_client: TestClient) -> None:
    app_client.app.state.settings.rate_limit_auth_per_min = 3  # type: ignore[attr-defined]
    body = {"email": "nobody@example.com", "password": "whatever1"}
    codes = [app_client.post("/api/v1/auth/login", json=body).status_code for _ in range(5)]
    assert codes == [401, 401, 401, 429, 429]
    r = app_client.post("/api/v1/auth/login", json=body)
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0


def test_watchlist_with_cached_digest(app_client: TestClient) -> None:
    import asyncio

    h = signup(app_client)
    assert app_client.get("/api/v1/watchlist").status_code == 401
    r = app_client.post("/api/v1/watchlist/items", json={"symbol": "tcs"}, headers=h)
    assert r.status_code == 201 and [i["symbol"] for i in r.json()["items"]] == ["TCS"]
    assert (
        app_client.post("/api/v1/watchlist/items", json={"symbol": "ZZZZ"}, headers=h).status_code
        == 404
    )
    digest = Digest(
        symbol="TCS",
        date=date.today(),
        headline="TCS rose.",
        bullets=["b"],
        tone="positive",
        generated_at=datetime.now(UTC),
    )
    asyncio.run(app_client.app.state.digest_cache.put(digest))  # type: ignore[attr-defined]
    items = app_client.get("/api/v1/watchlist", headers=h).json()["items"]
    assert items[0]["digest"]["headline"] == "TCS rose."
    assert app_client.delete("/api/v1/watchlist/items/TCS", headers=h).json()["items"] == []
    assert app_client.delete("/api/v1/watchlist/items/TCS", headers=h).status_code == 404


def test_alerts_create_list_delete(app_client: TestClient) -> None:
    h = signup(app_client)
    r = app_client.post("/api/v1/alerts", json={"text": "Alert me if TCS crosses 4000"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "created"
    alerts = app_client.get("/api/v1/alerts", headers=h).json()
    assert alerts[0]["rule"]["condition"]["level"] == 4000
    other = signup(app_client, "b@example.com")
    assert app_client.get("/api/v1/alerts", headers=other).json() == []  # per-user isolation
    aid = alerts[0]["id"]
    assert app_client.delete(f"/api/v1/alerts/{aid}", headers=other).status_code == 404
    assert app_client.delete(f"/api/v1/alerts/{aid}", headers=h).json() == {"deleted": True}


def test_alerts_websocket_streams_only_own_hits(app_client: TestClient) -> None:
    h = signup(app_client)
    token = h["Authorization"].split()[1]
    me = app_client.get("/api/v1/auth/me", headers=h).json()["id"]
    bus = app_client.app.state.alert_bus  # type: ignore[attr-defined]
    app_client.app.state.settings.ws_heartbeat_ms = 50  # type: ignore[attr-defined]
    with app_client.websocket_connect(f"/ws/alerts?token={token}") as ws:
        assert ws.receive_json()["type"] == "ready"
        now = datetime.now(UTC)
        app_client.portal.call(
            bus.publish,
            AlertHit(  # type: ignore[attr-defined]
                alert_id=9,
                user_id="someone-else",
                symbol="X",
                rule_type="t",
                message="no",
                triggered_at=now,
            ),
        )
        app_client.portal.call(
            bus.publish,
            AlertHit(  # type: ignore[attr-defined]
                alert_id=7,
                user_id=me,
                symbol="TCS",
                rule_type="price_cross",
                message="yes",
                triggered_at=now,
            ),
        )
        msgs = [ws.receive_json() for _ in range(3)]
        alerts = [m for m in msgs if m["type"] == "alert"]
        assert [a["alert_id"] for a in alerts] == [7]
        assert any(m["type"] == "ping" for m in msgs)


def test_websocket_rejects_bad_token(app_client: TestClient) -> None:
    from starlette.websockets import WebSocketDisconnect

    with (
        pytest.raises(WebSocketDisconnect),
        app_client.websocket_connect("/ws/alerts?token=nope") as ws,
    ):
        ws.receive_json()


# --- alerts-mcp -----------------------------------------------------------------------------


async def test_alerts_mcp_tools(mcp_deps: Any) -> None:
    from mcp.server.fastmcp.exceptions import ToolError

    from mcp_servers.alerts.server import mcp as alerts
    from tests.fakes import FakeProvider, InMemoryRepo, make_bars

    store = InMemoryUserStore()
    mcp_deps.override(
        user_store=store,
        provider=FakeProvider({"TCS": make_bars(30)}),
        repo=InMemoryRepo(),
        cache=RedisCache(FakeRedis()),
    )
    uid = str(uuid.uuid4())
    rule = {
        "condition": {"type": "price_cross", "symbol": "TCS", "level": 1, "direction": "above"},
        "description": "TCS above 1",
    }
    created = structured(await alerts.call_tool("create_alert", {"user_id": uid, "rule": rule}))
    assert created["id"] == 1 and created["rule"]["condition"]["symbol"] == "TCS"
    listed = structured(await alerts.call_tool("list_alerts", {"user_id": uid}))
    assert len(listed) == 1
    check = structured(await alerts.call_tool("check_alert", {"rule": rule}))
    assert check["current_value"] is not None and "Crossing" in check["note"]
    with pytest.raises(ToolError, match="invalid alert rule"):
        await alerts.call_tool(
            "create_alert",
            {
                "user_id": uid,
                "rule": {
                    "condition": {
                        "type": "rsi",
                        "symbol": "TCS",
                        "level": 500,
                        "direction": "above",
                    },
                    "description": "x",
                },
            },
        )
    assert structured(await alerts.call_tool("delete_alert", {"user_id": uid, "alert_id": 1})) == {
        "deleted": True
    }


def test_database_outage_is_a_clear_503(client: TestClient) -> None:
    from sqlalchemy.exc import OperationalError

    class DownStore(InMemoryUserStore):
        async def get_user_by_email(self, email: str) -> Any:
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    client.app.state.user_store = DownStore()  # type: ignore[attr-defined]
    client.app.state.rate_limiter = RateLimiter(FakeRedis())  # type: ignore[attr-defined]
    r = client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "x"})
    assert r.status_code == 503 and "Database unavailable" in r.json()["detail"]
