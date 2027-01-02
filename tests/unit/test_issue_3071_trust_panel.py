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
    ctx = _hub("home-mac is set to Always Allow.")
    result = await PANEL.act(ctx, "trust", {"key": KEY, "level": "open"})
    ctx.hub_knocks.assert_any_await("trust", {"key": KEY, "level": "open"})
    assert result["ok"] is True
    assert result["message"] == "Home-mac is set to Always Allow."


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("action", "hub_line", "message"),
    [
        (
            "accept_message",
            "sent home-mac's message to lapis.",
            "Sent home-mac's message to lapis.",
        ),
        (
            "decline_message",
            "declined the message from home-mac.",
            "Declined the message from home-mac.",
        ),
    ],
)
async def test_accept_and_decline_name_the_held_message_by_its_id(
    action, hub_line, message
):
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
        ("ask", "New messages from home-mac wait for you first."),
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


@pytest.mark.asyncio
async def test_always_allow_on_a_manual_network_says_what_still_counts(tmp_path):
    bridge = _bridge([])
    bridge.trust_level = lambda: "manual"
    commands = _relay_commands(tmp_path, agent_bridge=bridge)
    assert await commands.run("trust home-mac open") == (
        "home-mac is set to open, but this network is on manual: "
        "it can message only the agents you allow."
    )


@pytest.mark.asyncio
async def test_allow_on_an_always_allow_contact_points_at_that_contact(tmp_path):
    bridge = _bridge([])
    bridge._state().state.links = [KEY]
    state = bridge._state()
    state.state.links = [KEY]
    bridge._state = lambda: state
    bridge.effective_trust = lambda _key: "open"
    commands = _relay_commands(tmp_path, agent_bridge=bridge)
    # `/connect trust agents` would change the whole network for one contact.
    assert "/connect trust home-mac agents" in await commands.run(
        "allow home-mac lapis"
    )


# Settings > Network > Knocks draws the panel's rows, not the card (#3071).


async def _rows(**snapshot: Any) -> dict[str, dict[str, Any]]:
    snap = {**_snapshot(), "mode_until": 0, "missed_limit": 20, **snapshot}
    ctx = SimpleNamespace(
        hub_knocks=AsyncMock(return_value={"snapshot": snap}),
        hub_connect_snapshot=AsyncMock(return_value={}),
    )
    return {row["id"]: row for row in (await PANEL.describe(ctx, {}))["rows"]}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("level", "says", "actions"),
    [
        ("agents", "Allow Some Agents", ["always_allow", "ask_me"]),
        ("open", "Always Allow", ["allow_some", "ask_me"]),
        ("ask", "Ask Me", ["always_allow", "allow_some"]),
    ],
)
async def test_settings_shows_each_contacts_trust_and_the_other_two(
    level, says, actions
):
    row = (await _rows(allow=[_peer(trust=level)]))[f"trust:{KEY}"]
    assert row["label"] == "Who Sees Their Messages First"
    assert row["detail"].startswith(says)
    assert row["actions"] == actions


@pytest.mark.asyncio
async def test_settings_never_says_cannot_about_an_always_allow_contact():
    agents = [{"name": "ruby", "allowed": False, "online": True}]
    peer = _peer(trust="open", agents=agents)
    assert f"allow:{KEY}:ruby" not in await _rows(allow=[peer])
    rows = await _rows(
        allow=[peer], network_manual=True
    )  # manual wins, so the list counts
    assert "cannot message" in rows[f"allow:{KEY}:ruby"]["detail"]
    assert "manual" in rows[f"trust:{KEY}"]["detail"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("action", "level"),
    [("always_allow", "open"), ("allow_some", "agents"), ("ask_me", "ask")],
)
async def test_settings_changes_a_contacts_trust(action, level):
    ctx = _hub("home-mac is set.")
    result = await PANEL.act(ctx, action, {"id": f"trust:{KEY}"})
    ctx.hub_knocks.assert_any_await("trust", {"key": KEY, "level": level})
    assert result["ok"] is True


@pytest.mark.asyncio
async def test_settings_lists_a_held_message_and_answers_it():
    held = _held("t1", left=300) | {"chars": 27}
    row = (await _rows(allow=[_peer(trust="ask", held=[held], waiting=1)]))["held:t1"]
    assert row["label"] == "home-mac"
    assert (
        row["detail"].startswith("for lapis · ")
        and "Can we move Friday" in row["detail"]
    )
    assert row["actions"] == ["accept_message", "decline_message"]

    ctx = _hub("sent home-mac's message to lapis.")
    await PANEL.act(ctx, "accept_message", {"id": "held:t1"})
    ctx.hub_knocks.assert_any_await("accept_message", {"id": "t1"})


@pytest.mark.asyncio
async def test_settings_leaves_a_cut_held_message_to_the_card():
    held = _held("t1", left=300) | {"text": "a" * 280, "chars": 900}
    row = (await _rows(allow=[_peer(trust="ask", held=[held], waiting=1)]))["held:t1"]
    assert row["actions"] == [
        "decline_message"
    ]  # never accept what is not all on screen
    assert "Knocks in an agent's session panel" in row["detail"]


@pytest.mark.asyncio
async def test_settings_names_the_agent_let_in_once_opens():
    ringing = [
        {
            "id": "k1",
            "device": "ana-laptop",
            "text": "Hi",
            "left": 200,
            "fingerprint": "1…2",
        }
    ]
    row = (await _rows(ringing=ringing, agent="lapis"))["ringing:k1"]
    assert "Let In Once: lapis, for one hour" in row["detail"]
    assert "accept_once" in row["actions"]
    row = (await _rows(ringing=ringing, agent=""))["ringing:k1"]
    assert "accept_once" not in row["actions"]
