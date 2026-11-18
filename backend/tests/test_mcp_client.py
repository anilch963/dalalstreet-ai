import pytest

from app.services.mcp_client import get_mcp_client, server_connections


def test_all_phase1_servers_configured_on_expected_ports() -> None:
    conns = server_connections()
    ports = {name: c["url"].split(":")[-1].split("/")[0] for name, c in conns.items()}
    assert {
        "market_data": "8101",
        "technicals": "8102",
        "flows": "8103",
        "news": "8104",
        "fundamentals": "8105",
    }.items() <= ports.items()
    assert all(c["transport"] == "sse" and c["url"].endswith("/sse") for c in conns.values())


def test_subset_and_unknown_server() -> None:
    assert list(server_connections(["flows"])) == ["flows"]
    with pytest.raises(KeyError):
        server_connections(["nope"])


def test_client_builds_without_connecting() -> None:
    assert get_mcp_client(["news"]) is not None
