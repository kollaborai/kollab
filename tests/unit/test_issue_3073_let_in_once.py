"""Let In Once (#3073): a ringing knock let in for one hour, one agent, saved nowhere.

Runs on a real client, bridge and knock service, as tests/unit/test_knock_accept.py
does; only the answer's trip through the directory is stood in for.
"""

import asyncio
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from nacl.signing import SigningKey

from plugins.hub import relay_agent as relay_agent_module
from plugins.hub.device_names import contact_route_hex
from plugins.hub.knocks import KnockService, Ringing
from plugins.hub.relay_agent import RelayAgentBridge
from plugins.hub.relay_client import RelayClient
from plugins.hub.relay_state import RelayError, RelayStateStore
from tests.unit.test_knocks_altview import _press, _screen, _snapshot

NOW = 1_800_000_000
HOUR = 3600
_SENDER = SigningKey.generate().verify_key.encode().hex()
_OTHER = SigningKey.generate().verify_key.encode().hex()
_KNOCK = "b" * 32
_SECOND = "c" * 32
_THIRD = "d" * 32
_LET_IN = (
    "ana-laptop can message operator for one hour; "
    "it is not added to your Knock List"
)


class _Clock:
    """Stands in for the relay agent's wall clock; a test moves it on."""

    def __init__(self, now: float):
        self.now = now

    def __call__(self) -> float:
        return self.now


class _Directory:
    def agents(self, _workspace):
        return [
            SimpleNamespace(agent_id="local-agent", name="operator"),
            SimpleNamespace(agent_id="other-agent", name="reviewer"),
        ]


class _Commands:
    """The owner's commands: a real client and knock service, no directory."""

    def __init__(self, bridge, client):
        self.client = client
        self.answers = []
        self.answer_result = "answered"
        self.knocks = KnockService(
            client,
            client.state_dir / "knocks.json",
            device_name=lambda: "laptop-kollab",
            bind_incoming=bridge._bind_knock_peer,
            bind_outgoing=bridge._bind_knocked_peer,
            bind_guest=bridge._bind_guest_peer,
            end_guest=bridge._end_guest_route,
            links_changed=AsyncMock(),
        )

        async def send_answer(entry, answer):
            self.answers.append((entry.id, answer))
            return self.answer_result

        self.knocks._send_answer = send_answer

    async def close(self):
        return None


def _bridge(tmp_path, now=NOW):
    plugin = SimpleNamespace(
        _identity=SimpleNamespace(agent_id="local-agent", identity="operator"),
        _on_message_received=AsyncMock(),
    )
    bridge = RelayAgentBridge(
        plugin, tmp_path, state_dir=tmp_path / "private-state", directory=_Directory()
    )
    # A real client: it keeps its own long-lived copy of the state file.
    client = RelayClient(tmp_path, state_dir=bridge.owner.state_dir)
    bridge.commands = _Commands(bridge, client)
    bridge._wall_clock = _Clock(now)
    return plugin, bridge


def _ring(bridge, key=_SENDER, device="ana-laptop", knock_id=_KNOCK):
    bridge.commands.knocks.ringing[knock_id] = Ringing(
        knock_id, key, device, "private introduction", {}, time.time() + 300
    )


async def _act(bridge, action, args):
    return await bridge._rpc_knocks(
        {"agent_id": "local-agent", "action": action, "args": args}
    )


def _disk(tmp_path):
    return RelayStateStore(tmp_path, tmp_path / "private-state").state


def _grants(bridge):
    bridge._state()
    room = bridge.commands.client.state.room
    return [(row["peer"], row["agent"]) for row in bridge.store.grants(room)]


@pytest.mark.asyncio
async def test_let_in_once_binds_one_agent_and_saves_no_contact(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)

    result = await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})

    assert result == {"text": _LET_IN}
    assert bridge.commands.answers == [(_KNOCK, "accept")]
    assert _grants(bridge) == [(_SENDER, "operator")]
    disk = _disk(tmp_path)
    assert disk.guests == {_SENDER: {"agent": "operator", "expires": NOW + HOUR}}
    assert disk.approvals == [_SENDER]
    assert disk.peer_trust == {_SENDER: "agents"}
    assert disk.links == [_SENDER]
    assert bridge.commands.knocks.store.contacts == {}
    assert _KNOCK not in bridge.commands.knocks.ringing
    assert bridge._knock_allow() == []  # a guest is never listed as a contact
    await bridge.close()


@pytest.mark.asyncio
async def test_a_guest_names_one_agent_and_a_second_agent_is_refused(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)
    await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})
    _ring(bridge, knock_id=_SECOND)

    result = await _act(bridge, "accept_once", {"id": _SECOND, "agent": "reviewer"})

    assert result == {"text": "connect: ana-laptop is already in for an hour"}
    assert _grants(bridge) == [(_SENDER, "operator")]
    guests = _disk(tmp_path).guests
    assert guests == {_SENDER: {"agent": "operator", "expires": NOW + HOUR}}
    assert _SECOND in bridge.commands.knocks.ringing
    await bridge.close()


@pytest.mark.asyncio
async def test_a_guest_keeps_its_hour_after_a_turn_ends(tmp_path):
    """The button, the card and the docs promise an hour, not one exchange."""
    from tests.unit.test_issue_3071_contact_trust import AGENT, wire

    plugin, bridge = _bridge(tmp_path)
    bridge.directory.agents = lambda _workspace: [
        SimpleNamespace(agent_id="local-agent", name="operator", is_coordinator=False),
        SimpleNamespace(agent_id="other-agent", name="reviewer", is_coordinator=False),
    ]
    plugin.on_network_turn_end = Mock()
    _ring(bridge)
    await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})

    payload = wire(
        bridge, _SENDER, 701, agent=AGENT, agent_id="local-agent",
        turn_end={"replies": 1, "failed": False},
    )
    await bridge._receive(_SENDER, "message", payload, _secure=True)
    record = bridge.store.task(payload["id"])
    await bridge._deliver_open_message(record)

    assert _SENDER in _disk(tmp_path).guests
    # Its next message inside the hour still reaches the agent.
    again = wire(bridge, _SENDER, 702, agent=AGENT, agent_id="local-agent")
    await bridge._receive(_SENDER, "message", again, _secure=True)
    assert bridge.store.task(again["id"])["state"] == "queued"
    await bridge.close()


@pytest.mark.asyncio
async def test_an_expired_guest_is_refused_at_its_next_call_without_a_tick(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)
    await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})
    bridge._wall_clock.now = NOW + HOUR + 1  # no tick runs

    with pytest.raises(RelayError, match="peer is not approved"):
        await bridge._receive(_SENDER, "peer.exchange", {})

    disk = _disk(tmp_path)
    assert disk.guests == {} and disk.approvals == [] and disk.links == []
    assert _grants(bridge) == []
    await bridge.close()


@pytest.mark.asyncio
async def test_an_expired_guest_is_removed_at_startup_before_the_relay_connects(
    tmp_path, monkeypatch
):
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)
    await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})
    await bridge.close()

    # The device restarts after the hour; the saved guest is still on disk.
    _plugin, restarted = _bridge(tmp_path, now=NOW + HOUR + 1)
    assert _SENDER in restarted.commands.client.state.approvals
    commands, restarted.commands = restarted.commands, None
    restarted.owner.acquire = lambda *_args: True
    restarted.plugin._identity.socket_path = "/tmp/agent.sock"
    restarted.plugin.config = None
    monkeypatch.setattr(relay_agent_module, "RelayCommands", lambda *_a, **_k: commands)
    at_connect = []

    def transport(*_args):
        at_connect.append(_disk(tmp_path).approvals)
        raise RuntimeError("the connection itself is not under test")

    monkeypatch.setattr(relay_agent_module, "SecureConversationTransport", transport)
    with pytest.raises(RuntimeError, match="not under test"):
        await restarted._ensure_owner()

    assert at_connect == [[]]
    disk = _disk(tmp_path)
    assert disk.guests == {} and disk.approvals == [] and disk.links == []
    assert _grants(restarted) == []
    await restarted.close()


@pytest.mark.asyncio
async def test_end_now_removes_the_guest_at_once(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)
    await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})

    result = await _act(bridge, "end_guest", {"route": contact_route_hex(_SENDER)})

    assert result == {"text": "ana-laptop is no longer let in"}
    disk = _disk(tmp_path)
    assert disk.guests == {} and disk.approvals == [] and disk.links == []
    assert disk.peer_trust == {} and disk.peer_devices == {}
    assert _grants(bridge) == []
    await bridge.close()


@pytest.mark.asyncio
async def test_a_let_in_once_whose_answer_cannot_be_sent_binds_nothing(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    bridge.commands.answer_result = "busy"
    _ring(bridge)

    result = await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})

    assert result == {
        "text": "connect: the accept to ana-laptop could not be sent; try again"
    }
    assert _KNOCK in bridge.commands.knocks.ringing
    disk = _disk(tmp_path)
    assert disk.guests == {} and disk.approvals == [] and disk.links == []
    assert disk.peer_devices == {} and disk.peer_trust == {}
    assert _grants(bridge) == []
    await bridge.close()


@pytest.mark.asyncio
async def test_accepting_a_guest_ends_the_guest_first(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)
    await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})
    _ring(bridge, knock_id=_SECOND)

    result = await _act(bridge, "accept", {"id": _SECOND})

    assert result["text"].startswith("accepted ana-laptop.")
    disk = _disk(tmp_path)
    assert disk.guests == {}
    assert disk.approvals == [_SENDER] and disk.peer_trust == {_SENDER: "agents"}
    assert _grants(bridge) == []
    allowed = [
        agent["allowed"]
        for peer in bridge._knock_allow()
        if peer["key"] == _SENDER
        for agent in peer["agents"]
    ]
    assert allowed and not any(allowed)  # a contact with nothing allowed yet
    await bridge.close()


@pytest.mark.asyncio
async def test_a_device_whose_hour_ended_rings_like_any_new_knock(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)
    await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})
    bridge._wall_clock.now = NOW + HOUR + 1
    await bridge._drop_expired_guests()

    knocks = bridge.commands.knocks
    assert knocks._admit(contact_route_hex(_SENDER), _SENDER) == "ring"
    assert _SENDER not in bridge.commands.client.state.approvals
    assert contact_route_hex(_SENDER) not in knocks.store.contacts
    await bridge.close()


@pytest.mark.asyncio
async def test_the_21st_guest_is_refused_as_too_many(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    state = bridge._state()
    for _ in range(20):
        key = SigningKey.generate().verify_key.encode().hex()
        state.state.guests[key] = {"agent": "operator", "expires": NOW + HOUR}
    state.save()
    _ring(bridge)

    result = await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})

    assert result == {"text": "connect: too many guests right now"}
    assert _KNOCK in bridge.commands.knocks.ringing
    disk = _disk(tmp_path)
    assert len(disk.guests) == 20 and _SENDER not in disk.guests
    assert disk.approvals == []
    await bridge.close()


@pytest.mark.asyncio
async def test_a_contact_and_a_member_are_refused_and_nothing_changes(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)
    await _act(bridge, "accept", {"id": _KNOCK})  # a contact: a normal Accept
    bridge.commands.client.approve(_OTHER)  # a member: approved, never linked
    _ring(bridge, knock_id=_SECOND)
    _ring(bridge, key=_OTHER, device="bob-desk", knock_id=_THIRD)
    before = _disk(tmp_path)

    contact = await _act(bridge, "accept_once", {"id": _SECOND, "agent": "operator"})
    member = await _act(bridge, "accept_once", {"id": _THIRD, "agent": "operator"})

    assert contact == {"text": "connect: ana-laptop is already saved on this network"}
    assert member == {"text": "connect: bob-desk is already saved on this network"}
    disk = _disk(tmp_path)
    assert disk.guests == {} and _grants(bridge) == []
    assert disk.approvals == before.approvals and disk.links == before.links
    assert disk.peer_trust == before.peer_trust
    await bridge.close()


def test_a_state_file_without_guests_loads_with_none(tmp_path):
    RelayStateStore(tmp_path, tmp_path / "private-state").save()
    path = tmp_path / "private-state" / "state.json"
    payload = json.loads(path.read_text())
    payload.pop("guests", None)  # what a state file from before #3073 looks like
    path.write_text(json.dumps(payload))

    assert RelayStateStore(tmp_path, tmp_path / "private-state").state.guests == {}


@pytest.mark.asyncio
async def test_an_expiry_write_that_fails_binds_nothing_and_keeps_it_ringing(
    tmp_path, monkeypatch
):
    _plugin, bridge = _bridge(tmp_path)
    real_save = RelayStateStore.save

    def failing_save(self):
        if self.state.guests:
            raise OSError("disk full")
        return real_save(self)

    monkeypatch.setattr(RelayStateStore, "save", failing_save)
    _ring(bridge)

    result = await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})

    assert result == {
        "text": "connect: could not save ana-laptop for one hour; it is still ringing"
    }
    assert _KNOCK in bridge.commands.knocks.ringing
    assert bridge.commands.answers == []
    disk = _disk(tmp_path)
    assert disk.guests == {} and disk.approvals == [] and disk.links == []
    assert disk.peer_devices == {} and disk.peer_trust == {}
    assert _grants(bridge) == []
    await bridge.close()


@pytest.mark.asyncio
async def test_a_guest_can_only_name_an_agent_running_here(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)

    result = await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "ghost"})

    assert result == {"text": "connect: ghost is not running here"}
    assert _KNOCK in bridge.commands.knocks.ringing
    disk = _disk(tmp_path)
    assert disk.guests == {} and disk.approvals == [] and disk.links == []
    await bridge.close()


@pytest.mark.asyncio
async def test_an_unwired_let_in_once_refuses_and_keeps_the_knock_ringing(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    unwired = KnockService(bridge.commands.client, tmp_path / "unwired-knocks.json")
    unwired.ringing[_KNOCK] = Ringing(
        _KNOCK, _SENDER, "ana-laptop", "hi", {}, time.time() + 300
    )

    text = await unwired.act(
        "accept_once", {"id": _KNOCK, "agent": "operator"}, agent="operator"
    )

    assert text == "connect: Let In Once is not available here"
    assert _KNOCK in unwired.ringing
    assert _disk(tmp_path).approvals == []
    await bridge.close()


@pytest.mark.asyncio
async def test_the_knock_list_names_guests_by_route_and_never_by_key(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)
    await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})

    result = await bridge._rpc_knocks(
        {"agent_id": "local-agent", "action": "list", "args": {}}
    )

    snapshot = result["snapshot"]
    assert snapshot["agent"] == "operator"
    assert snapshot["guests"] == [
        {
            "route": contact_route_hex(_SENDER),
            "device": "ana-laptop",
            "agent": "operator",
            "left": HOUR,
        }
    ]
    assert _SENDER not in json.dumps(snapshot)
    await bridge.close()


@pytest.mark.asyncio
async def test_a_client_save_keeps_a_new_guest_and_never_revives_an_ended_one(tmp_path):
    # The client saves its whole long-lived copy, so it must take the guests from disk.
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)
    await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})
    bridge.commands.client.remember_announced([_SECOND])
    assert list(_disk(tmp_path).guests) == [_SENDER]

    await _act(bridge, "end_guest", {"route": contact_route_hex(_SENDER)})
    bridge.commands.client.remember_announced([_THIRD])
    assert _disk(tmp_path).guests == {}


@pytest.mark.asyncio
async def test_a_removed_guest_can_be_let_in_again_within_the_hour(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)
    await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})

    bridge.commands.client.revoke(_SENDER)

    assert _disk(tmp_path).guests == {}
    _ring(bridge, knock_id=_SECOND)
    again = await _act(bridge, "accept_once", {"id": _SECOND, "agent": "operator"})
    assert again == {"text": _LET_IN}


@pytest.mark.asyncio
async def test_a_new_room_has_no_guests(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)
    await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})

    bridge.commands.client.rotate_room()

    assert _disk(tmp_path).guests == {}


async def _one_loop(bridge):
    """One pass of the bridge's own loop, with only the knock timer due."""
    for name in ("directory", "busy_directory", "arrivals", "peer_refresh", "outbox"):
        setattr(bridge, f"_next_{name}", time.monotonic() + HOUR)

    async def stop():
        bridge._closed = True
        raise RuntimeError("the rest of the pass is not under test")

    bridge._consume_acp_returns = stop
    await bridge._run()


@pytest.mark.asyncio
async def test_the_owners_timer_ends_a_guest_whose_hour_is_over(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)
    await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})
    bridge._wall_clock.now = NOW + HOUR

    await _one_loop(bridge)

    assert _disk(tmp_path).guests == {}
    assert _disk(tmp_path).approvals == []


@pytest.mark.asyncio
async def test_an_agent_that_does_not_own_the_relay_leaves_guests_alone(
    tmp_path, caplog
):
    # Every agent process runs this loop; only the relay's owner has a client.
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)
    await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})
    bridge._wall_clock.now = NOW + HOUR
    bridge.commands = None
    bridge._ensure_owner = AsyncMock()

    await _one_loop(bridge)

    assert "could not end an expired guest" not in caplog.text
    assert list(_disk(tmp_path).guests) == [_SENDER]


_GUEST = {
    "route": "a1b2c3d4e5f60718",
    "device": "ana-laptop",
    "agent": "operator",
    "left": 3540,
}


@pytest.mark.asyncio
async def test_the_terminal_knock_screen_lets_in_once_and_ends_a_guest():
    view, renderer, acted, _state = await _screen(_snapshot(guests=[_GUEST]))

    await _press(view, "o")
    await _press(view, "ArrowDown", "e")

    assert acted == [
        ("accept_once", {"id": "1" * 32}),
        ("end_guest", {"route": _GUEST["route"]}),
    ]
    assert "ana-laptop" in renderer.text() and "operator" in renderer.text()
    assert "59:00" in renderer.text()


# --- findings of the first source review ------------------------------------------


def test_the_expiry_is_saved_before_the_device_is_let_in(tmp_path):
    # A crash between the two must leave an hour that still ends, never open access.
    _plugin, bridge = _bridge(tmp_path)
    client, seen = bridge.commands.client, []
    approve = client.approve

    def watched(key):
        seen.append(list(_disk(tmp_path).guests))
        approve(key)

    client.approve = watched
    bridge._bind_guest_peer(_SENDER, "ana-laptop", "operator")
    assert seen == [[_SENDER]]


def test_a_guest_never_gets_an_agent_from_an_earlier_visit(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    bridge._state()
    bridge.store.grant(bridge.commands.client.state.room, _SENDER, "reviewer")
    bridge._bind_guest_peer(_SENDER, "ana-laptop", "operator")
    assert _grants(bridge) == [(_SENDER, "operator")]


@pytest.mark.asyncio
async def test_rejecting_while_the_answer_is_on_its_way_wins(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)

    async def answer(_entry, _answer):
        await _act(bridge, "reject", {"id": _KNOCK})
        return "answered"

    bridge.commands.knocks._send_answer = answer
    result = await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})
    assert result["text"].startswith("connect:")
    assert _disk(tmp_path).guests == {} and _disk(tmp_path).approvals == []


@pytest.mark.asyncio
async def test_a_cancelled_let_in_once_lets_nobody_in(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)
    bridge.commands.knocks._send_answer = AsyncMock(side_effect=asyncio.CancelledError)
    with pytest.raises(asyncio.CancelledError):
        await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})
    assert _disk(tmp_path).guests == {} and _disk(tmp_path).approvals == []


def test_a_late_failure_never_removes_a_contact_accepted_since(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    undo = bridge._bind_guest_peer(_SENDER, "ana-laptop", "operator")
    bridge._bind_knock_peer(_SENDER, "ana-laptop")  # a second knock, accepted for good
    undo()
    assert _disk(tmp_path).approvals == [_SENDER]
    assert _disk(tmp_path).links == [_SENDER]


@pytest.mark.asyncio
async def test_a_guest_of_another_network_is_refused_after_its_hour_too(tmp_path):
    # A folder on two networks keeps one state file for each.
    _plugin, bridge = _bridge(tmp_path)
    other = RelayClient(tmp_path, state_dir=tmp_path / "second-network")
    other.approve(_SENDER)
    other.state.links = [_SENDER]
    other.state.guests = {_SENDER: {"agent": "operator", "expires": NOW - 1}}
    other._store.save()
    with pytest.raises(RelayError, match="peer is not approved"):
        await bridge._receive(
            _SENDER, "secure_identity", {}, _commands=SimpleNamespace(client=other)
        )


@pytest.mark.asyncio
async def test_a_guest_never_gets_more_than_its_one_agent(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    _ring(bridge)
    await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})
    refusal = (
        "is in for one hour, with one agent; accept its next knock to give it more"
    )

    for level in ("open", "ask"):
        with pytest.raises(RelayError, match=refusal):
            bridge.set_peer_trust(_SENDER, level)
    line = await bridge.application_command(
        "allow", f"{_SENDER} reviewer", source_agent="operator"
    )

    assert refusal in line
    assert _disk(tmp_path).peer_trust == {_SENDER: "agents"}
    assert _grants(bridge) == [(_SENDER, "operator")]
    await bridge.close()
