"""The Knocks card in an agent's session panel reads the knocks panel's data and knocks by address (#3075)."""

import asyncio

from kollabor.panels import connect as connect_panel
from plugins.hub.device_names import contact_route_hex
from tests.unit.test_panels_connect import KNOCKS_SNAPSHOT, SNAP, Hub

KNOCKS = connect_panel.PANELS["connect-knocks"]
PEER = "cd" * 32
ALLOW = [{"key": PEER, "device": "friend-desk", "agents": [{"name": "lapis", "allowed": True, "online": True}]}]


def _describe(hub):
    return asyncio.run(KNOCKS.describe(hub, {}))


def test_card_data_has_own_address_and_each_list():
    hub = Hub(knocks={**KNOCKS_SNAPSHOT, "allow": ALLOW})
    data = _describe(hub)["knocks"]
    assert data["address"] == SNAP["contact_route"]
    assert data["mode"] == "everyone" and data["online"] is True
    ringing = data["ringing"][0]
    assert ringing == {"id": "1" * 32, "device": "other-box", "text": "hi,\nit is  me", "left": 271}
    assert data["missed"][0]["id"] == "2" * 32 and data["missed"][0]["at"] == 1_800_000_000
    assert data["calls"][0]["target"] == "kollabor.ai/c/1a2b3c4d5e6f7a8b"
    assert data["expected"] == ["fedcba9876543210"]
    assert data["blocked"] == [{"route": "0123456789abcdef", "device": "spam-box"}]


def test_each_contact_carries_its_route_for_knock_back_and_block():
    hub = Hub(knocks={**KNOCKS_SNAPSHOT, "allow": ALLOW})
    contact = _describe(hub)["knocks"]["contacts"][0]
    assert contact == {
        "key": PEER,
        "device": "friend-desk",
        "route": contact_route_hex(PEER),
        "trust": "agents",
        "held": [],
        "waiting": 0,
        "agents": [{"name": "lapis", "allowed": True, "online": True}],
    }


def test_card_data_survives_a_missing_overview():
    hub = Hub(snap=RuntimeError("no hub"), knocks=KNOCKS_SNAPSHOT)
    data = _describe(hub)["knocks"]
    assert data["address"] == "" and data["contacts"] == []


def test_knock_by_pasted_address_rings_that_route():
    hub = Hub(knocks=KNOCKS_SNAPSHOT)
    result = asyncio.run(KNOCKS.act(hub, "knock", {"address": " kollabor.ai/c/8F3A2C1D9E4B7A60 "}))
    assert result["ok"] is True
    sent = [c for c in hub.calls if c[:2] == ("knocks", "knock")]
    assert sent and sent[0][2]["domain"] == "kollabor.ai" and sent[0][2]["route"] == "8f3a2c1d9e4b7a60"
    assert sent[0][2]["text"]


def test_knock_with_a_bare_route_uses_this_networks_domain():
    hub = Hub(knocks=KNOCKS_SNAPSHOT)
    asyncio.run(KNOCKS.act(hub, "knock", {"address": "8f3a2c1d9e4b7a60"}))
    sent = [c for c in hub.calls if c[:2] == ("knocks", "knock")][0]
    assert sent[2]["domain"] == "kollabor.ai"


def test_knock_refuses_something_that_is_not_an_address():
    hub = Hub(knocks=KNOCKS_SNAPSHOT)
    result = asyncio.run(KNOCKS.act(hub, "knock", {"address": "hello there"}))
    assert result["ok"] is False and "address" in result["errors"]
    assert not [c for c in hub.calls if c[:2] == ("knocks", "knock")]
