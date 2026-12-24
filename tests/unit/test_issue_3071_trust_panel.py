"""Per-contact trust on the Knocks panel and `/connect trust <device> <level>` (#3071)."""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from kollabor.panels.connect import PANELS, _card_data
from plugins.hub.relay_state import RelayError
from tests.unit.test_hub_network_surface import _relay_commands

KEY = "cd" * 32
PANEL = PANELS["connect-knocks"]


def _peer(**extra: Any) -> dict[str, Any]:
    """One accepted device as the hub's knock list shows it (`_knock_allow`)."""
    return {
        "key": KEY,
        "device": "home-mac",
        "agents": [{"name": "lapis", "allowed": True, "online": True}],
        **extra,
    }


def _snapshot(*allow: dict[str, Any]) -> dict[str, Any]:
    return {
        "domain": "kollabor.ai",
        "mode": "everyone",
        "online": True,
        "ringing": [],
        "calls": [],
        "missed": [],
        "blocked": [],
        "contacts": [],
        "allow": list(allow),
    }


def _held(message_id: str, *, left: float) -> dict[str, Any]:
    """A held message as the store lists it: `expires` is an absolute time."""
    now = time.time()
    return {
        "id": message_id,
        "agent": "lapis",
        "agent_id": "a1",
        "text": "Can we move Friday to 3 PM?",
        "at": now - 30,
        "expires": now + left,
    }


def test_card_data_gives_each_contact_its_trust_and_held_messages():
    row = _held("t1", left=300)
    card = _card_data(_snapshot(_peer(trust="ask", held=[row], waiting=1)), None)
    contact = card["contacts"][0]
    assert contact["trust"] == "ask"
    assert contact["waiting"] == 1
    assert set(contact["held"][0]) == {"id", "agent", "text", "at", "left"}
    assert contact["held"][0]["id"] == "t1"
    assert contact["held"][0]["agent"] == "lapis"
    assert contact["held"][0]["at"] == row["at"]
    assert 295 <= contact["held"][0]["left"] <= 300


def test_waiting_counts_every_message_while_held_lists_only_those_given():
    rows = [_held("t1", left=600), _held("t2", left=500)]
    card = _card_data(_snapshot(_peer(trust="ask", held=rows, waiting=7)), None)
    assert card["contacts"][0]["waiting"] == 7
    assert [row["id"] for row in card["contacts"][0]["held"]] == ["t1", "t2"]


def test_an_expired_message_shows_no_time_left():
    row = _held("t1", left=-5)
    card = _card_data(_snapshot(_peer(trust="ask", held=[row], waiting=1)), None)
    assert card["contacts"][0]["held"][0]["left"] == 0


def test_a_device_with_no_saved_level_reads_as_agents_with_nothing_waiting():
    contact = _card_data(_snapshot(_peer()), None)["contacts"][0]
    assert (contact["trust"], contact["held"], contact["waiting"]) == ("agents", [], 0)


def _hub(text: str) -> SimpleNamespace:
    """A window's context whose hub answers `text` to every knock action."""
    return SimpleNamespace(hub_knocks=AsyncMock(return_value={"text": text}))


@pytest.mark.asyncio
async def test_trust_sends_the_device_and_level_and_reports_the_hub_line():
    ctx = _hub("home-mac is set to open.")
    result = await PANEL.act(ctx, "trust", {"key": KEY, "level": "open"})
    ctx.hub_knocks.assert_any_await("trust", {"key": KEY, "level": "open"})
    assert result["ok"] is True
    assert result["message"] == "Home-mac is set to open."


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("action", "hub_line", "message"),
    [
        ("accept_message", "sent home-mac's message to lapis.", "Sent home-mac's message to lapis."),
        ("decline_message", "declined the message from home-mac.", "Declined the message from home-mac."),
    ],
)
async def test_accept_and_decline_name_the_held_message_by_its_id(action, hub_line, message):
    ctx = _hub(hub_line)
    result = await PANEL.act(ctx, action, {"id": "t1"})
    ctx.hub_knocks.assert_any_await(action, {"id": "t1"})
    assert result["ok"] is True
    assert result["message"] == message


@pytest.mark.asyncio
async def test_a_held_message_that_is_gone_is_an_error_like_the_other_actions():
    ctx = _hub("connect: that message is no longer waiting")
    result = await PANEL.act(ctx, "accept_message", {"id": "t9"})
    assert result["ok"] is False
    assert result["message"] == "That message is no longer waiting"


def _bridge(calls: list, *, refuse: str = "") -> SimpleNamespace:
    """The relay's agent bridge: it knows one device by name and records levels set."""

    def set_peer_trust(key: str, level: str) -> str:
        if refuse:
            raise RelayError(refuse)
        calls.append((key, level))
        return level

    return SimpleNamespace(
        set_peer_trust=set_peer_trust,
        _state=lambda: SimpleNamespace(
            state=SimpleNamespace(peer_devices={KEY: "home-mac"})
        ),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("level", "reply"),
    [
        ("open", "home-mac can now message any of your agents without asking."),
        ("agents", "home-mac may message only the agents you allow."),
        ("ask", "Every message from home-mac waits for you first."),
    ],
)
async def test_trust_with_a_device_sets_that_contacts_level(tmp_path, level, reply):
    calls: list = []
    commands = _relay_commands(tmp_path, agent_bridge=_bridge(calls))
    assert await commands.run(f"trust home-mac {level}") == reply
    assert calls == [(KEY, level)]


@pytest.mark.asyncio
async def test_a_level_the_hub_refuses_is_a_connect_error(tmp_path):
    refusal = (
        "a peer's trust can only be set to agents; "
        "open and manual apply to the whole network"
    )
    commands = _relay_commands(tmp_path, agent_bridge=_bridge([], refuse=refusal))
    assert await commands.run("trust home-mac open") == f"connect: {refusal}"


@pytest.mark.asyncio
async def test_one_word_still_sets_the_whole_networks_level(tmp_path):
    bridge = SimpleNamespace(set_trust_level=lambda level: level)
    commands = _relay_commands(tmp_path, agent_bridge=bridge)
    reply = await commands.run("trust agents")
    assert reply.startswith("trust for kollabor.ai is now agents")
