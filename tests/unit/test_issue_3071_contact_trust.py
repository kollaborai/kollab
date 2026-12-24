"""Per-contact trust and the hold queue (#3071), on the hub and store side."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from nacl.signing import SigningKey

from kollabor.state.remote import RemoteStateService
from plugins.hub import device_names
from plugins.hub import relay_conversations as module
from plugins.hub.local_directory import LocalAgent
from plugins.hub.relay_conversations import (
    ConversationRejection,
    ConversationStore,
    RelayAddress,
)
from plugins.hub.relay_owner import RPC_RESPONSE_LIMIT
from plugins.hub.relay_state import RelayError, RelayStateStore
from tests.unit.test_hub_network_cli_requests import _make_plugin
from tests.unit.test_knock_accept import _bridge
from tests.unit.test_knocks_altview import _press, _screen, _snapshot
from tests.unit.test_relay_conversations import (
    LOCAL_AGENT,
    OTHER_PEER,
    PEER,
    REMOTE_AGENT,
    REMOTE_WORKSPACE,
    ROOM,
    WORKSPACE,
    message,
    outbound,
    result,
)

AGENT_ID = "local-agent"
AGENT = "operator"
SCRIBE_ID = "scribe-agent"
SCRIBE = "scribe"
NAMES = {AGENT_ID: AGENT, SCRIBE_ID: SCRIBE}
SENDER = SigningKey.generate().verify_key.encode().hex()
MEMBER = SigningKey.generate().verify_key.encode().hex()
# Fixed for the whole module so a retried message has the same fingerprint.
DEADLINE = int(time.time()) + 1800


class _Clock:
    """Stands in for time in the conversation store; everything else is real."""

    def __init__(self, now: int) -> None:
        self.now = now

    def time(self) -> float:
        return self.now

    def __getattr__(self, name):
        return getattr(time, name)


@pytest.fixture
def clock(monkeypatch):
    fake = _Clock(int(time.time()))
    monkeypatch.setattr(module, "time", fake)
    return fake


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "network"
    root.mkdir(mode=0o700)
    return ConversationStore(root, WORKSPACE)


def tid(number: int) -> str:
    return f"{number:032x}"


def held(store, number=1, *, peer=PEER, agent="sapphire", **updates):
    store.grant(ROOM, peer, agent)
    value = message(number, **updates)
    return store.admit(ROOM, peer, value, agent_name=agent, hold=True)


class _Agents:
    """The local agents this device runs, as its directory lists them."""

    truncated = False

    def __init__(self, *agent_ids: str) -> None:
        self.agent_ids = agent_ids

    def agents(self, _workspace):
        return [
            LocalAgent(
                "1" * 32,
                "2" * 32,
                agent_id,
                NAMES[agent_id],
                False,
                "waiting",
                "/tmp/workspace",
                "workspace",
                "/tmp/agent.sock",
                1,
                time.time(),
            )
            for agent_id in self.agent_ids
        ]

    def publishable_agents(
        self, _workspace, workspace_id, device_name=None, *, include_agent_type=True
    ):
        return [
            {
                "machine_id": row.machine_id,
                "workspace_id": workspace_id,
                "agent_id": row.agent_id,
                "name": row.name,
                "is_coordinator": False,
                "state": row.state,
                "device": device_name or "test-device",
            }
            for row in self.agents(None)
        ]


@pytest.fixture
def owner(tmp_path):
    _plugin, bridge = _bridge(tmp_path)
    bridge.directory = _Agents(AGENT_ID, SCRIBE_ID)
    bridge._rpc_deliver = AsyncMock(return_value={})
    return bridge


def store_of(owner):
    owner._state()
    return owner.store


def link(owner, peer):
    owner.commands.client.approve(peer)
    owner.set_peer_link(peer)


def contact(owner, peer, level="agents", grant=None):
    link(owner, peer)
    owner.set_peer_trust(peer, level)
    if grant is not None:
        store_of(owner).grant(owner.commands.client.state.room, peer, grant)


def wire(owner, peer, number, *, agent=AGENT, agent_id=AGENT_ID, **updates):
    client = owner.commands.client
    value = {
        "id": tid(number),
        "thread_id": tid(number),
        "reply_to": "",
        "from": str(RelayAddress(peer, REMOTE_WORKSPACE, REMOTE_AGENT)),
        "to": str(RelayAddress(client.public_key, client.state.workspace_id, agent_id)),
        "from_identity": "remote",
        "from_coordinator": False,
        "to_identity": agent,
        "to_coordinator": False,
        "content": "Please check the build.",
        "kind": "message",
        "expires_at": DEADLINE,
    }
    value.update(updates)
    return value


async def send(owner, peer, number, **updates):
    payload = wire(owner, peer, number, **updates)
    return await owner._receive(peer, "message", payload, _secure=True)


async def act(owner, action, *, agent_id=AGENT_ID, **args):
    params = {"agent_id": agent_id, "action": action, "args": args}
    return await owner._rpc_knocks(params)


def status_request(owner, number):
    client = owner.commands.client
    to = str(RelayAddress(client.public_key, client.state.workspace_id, AGENT_ID))
    return {"id": tid(number), "to": to}


# --- device names and the state file -------------------------------------------


def test_peer_levels_are_open_agents_and_ask_and_network_levels_stay():
    assert device_names.PEER_TRUST_LEVELS == ("open", "agents", "ask")
    assert device_names.TRUST_LEVELS == ("open", "agents", "manual")
    assert device_names.validate_peer_trust("ask") == "ask"
    with pytest.raises(ValueError):
        device_names.validate_peer_trust("manual")


def test_an_old_state_file_loads_and_an_ask_level_round_trips(tmp_path):
    root, private = tmp_path, tmp_path / "private-state"
    first = RelayStateStore(root, private)
    first.state.peer_trust.update({SENDER: "agents", MEMBER: "open"})
    first.save()
    reloaded = RelayStateStore(root, private)
    assert reloaded.state.peer_trust == {SENDER: "agents", MEMBER: "open"}
    reloaded.state.peer_trust[SENDER] = "ask"
    reloaded.save()
    assert RelayStateStore(root, private).state.peer_trust[SENDER] == "ask"


# --- set_peer_trust ---------------------------------------------------------------


@pytest.mark.parametrize("level", ["open", "agents", "ask"])
def test_each_level_can_be_set_on_a_contact(owner, level):
    link(owner, SENDER)
    assert owner.set_peer_trust(SENDER, level) == level
    assert owner._state().state.peer_trust[SENDER] == level


def test_a_member_device_can_only_be_agents(owner):
    owner.commands.client.approve(MEMBER)
    with pytest.raises(RelayError, match="can only be set to agents"):
        owner.set_peer_trust(MEMBER, "open")
    with pytest.raises(RelayError, match="trust: open, agents or manual"):
        owner.set_peer_trust(MEMBER, "ask")
    assert owner.set_peer_trust(MEMBER, "agents") == "agents"


def test_a_failed_save_puts_the_old_level_back(owner, monkeypatch):
    contact(owner, SENDER, "agents")
    used = []  # _state() opens a new store per call, so record the one that saved

    def disk_full(store):
        used.append(store)
        raise OSError("disk full")

    monkeypatch.setattr(RelayStateStore, "save", disk_full)
    with pytest.raises(OSError):
        owner.set_peer_trust(SENDER, "ask")
    assert used[0].state.peer_trust[SENDER] == "agents"
    assert owner._state().state.peer_trust[SENDER] == "agents"  # still on disk


# --- admission, the hold and the directory ------------------------------------------


@pytest.mark.asyncio
async def test_an_ask_message_on_a_manual_network_is_held_and_reads_queued(owner):
    contact(owner, SENDER, "ask", grant=AGENT)
    owner.set_trust_level("manual")
    receipt = await send(owner, SENDER, 3)
    assert receipt["state"] == "queued"
    assert store_of(owner).task(tid(3))["state"] == "held"
    owner._rpc_deliver.assert_not_awaited()


@pytest.mark.asyncio
async def test_an_ask_message_without_a_grant_is_refused(owner):
    contact(owner, SENDER, "ask")
    with pytest.raises(ConversationRejection):
        await send(owner, SENDER, 5)
    assert store_of(owner).task(tid(5)) is None


@pytest.mark.asyncio
async def test_an_open_contact_is_admitted_without_a_grant_and_sees_every_agent(
    owner,
):
    contact(owner, SENDER, "open")
    assert (await send(owner, SENDER, 4))["state"] == "queued"
    listing = await owner._receive(SENDER, "directory", {}, _secure=True)
    assert {row["name"] for row in listing["agents"]} == {AGENT, SCRIBE}
    with pytest.raises(Exception, match="is not a member"):
        await owner.attach_target(SENDER, AGENT_ID, AGENT)
    refused = await owner._receive(
        SENDER,
        "agent_settings",
        {"name": AGENT, "agent_id": AGENT_ID, "operation": "x", "data": {}},
        _secure=True,
    )
    assert refused["status"] == 403


@pytest.mark.asyncio
async def test_an_agents_contact_sees_only_the_agents_it_may_message(owner):
    contact(owner, SENDER, "agents", grant=AGENT)
    listing = await owner._receive(SENDER, "directory", {}, _secure=True)
    assert [row["name"] for row in listing["agents"]] == [AGENT]


def test_an_expected_answer_is_queued_and_never_held(store):
    request = outbound()
    store.expect(ROOM, request)
    value = result(request=request)
    receipt = store.admit(ROOM, PEER, value, agent_name="sapphire", hold=True)
    assert receipt["state"] == "queued"


def test_the_queue_never_lists_a_held_message_but_lists_a_queued_one(store):
    held(store, 1)
    store.grant(ROOM, PEER, "sapphire")
    store.admit(ROOM, PEER, message(2), agent_name="sapphire")
    assert [row["id"] for row in store.queued(LOCAL_AGENT)] == [tid(2)]


def test_the_twenty_first_held_message_from_one_peer_is_refused(store):
    for number in range(1, 21):
        assert held(store, number)["state"] == "held"
    with pytest.raises(RelayError, match="receiving agent queue is full"):
        held(store, 21)


def test_twenty_held_messages_do_not_block_another_sender(store):
    for number in range(1, 21):
        held(store, number)
    store.grant(ROOM, OTHER_PEER, "sapphire")
    other = message(
        99, **{"from": str(RelayAddress(OTHER_PEER, REMOTE_WORKSPACE, REMOTE_AGENT))}
    )
    receipt = store.admit(ROOM, OTHER_PEER, other, agent_name="sapphire")
    assert receipt["state"] == "queued"


# --- release, decline, cancel, expiry and revoke ----------------------------------


@pytest.mark.asyncio
async def test_accepting_a_held_message_delivers_it_once(owner):
    contact(owner, SENDER, "ask", grant=AGENT)
    await send(owner, SENDER, 7)
    first = await act(owner, "accept_message", id=tid(7))
    assert not first["text"].startswith("connect:")
    assert store_of(owner).task(tid(7))["state"] == "queued"
    second = await act(owner, "accept_message", id=tid(7))
    assert second["text"].startswith("connect:")
    assert "no longer waiting" in second["text"]
    owner._rpc_deliver.assert_awaited_once_with({"id": tid(7)})


def test_a_released_message_is_not_expired_by_the_time_it_waited_held(store, clock):
    start = clock.now
    held(store, 8, expires_at=start + 3600)
    clock.now = start + 9 * 60
    assert store.release_held(tid(8))
    clock.now = start + 11 * 60
    assert store.expire_queued() == 0
    assert store.task(tid(8))["state"] == "queued"


@pytest.mark.asyncio
@pytest.mark.parametrize("gone", ["grant", "contact", "agent"])
async def test_accepting_is_refused_when_the_grant_contact_or_agent_is_gone(
    owner, gone
):
    contact(owner, SENDER, "ask", grant=AGENT)
    await send(owner, SENDER, 15)
    caller = AGENT_ID
    if gone == "grant":
        store_of(owner).revoke(owner.commands.client.state.room, SENDER, AGENT)
    elif gone == "contact":
        owner.commands.client.revoke(SENDER)
    else:
        owner.directory = _Agents(SCRIBE_ID)
        caller = SCRIBE_ID
    answer = await act(owner, "accept_message", agent_id=caller, id=tid(15))
    assert answer["text"].startswith("connect:")
    assert store_of(owner).task(tid(15))["state"] != "queued"
    owner._rpc_deliver.assert_not_awaited()


@pytest.mark.asyncio
async def test_accepting_for_an_agent_that_restarted_says_what_to_do(owner):
    """A new session never inherits the old one's messages, even under its name."""
    contact(owner, SENDER, "ask", grant=AGENT)
    await send(owner, SENDER, 16)
    owner.directory = _Agents(SCRIBE_ID)
    line = (await act(owner, "accept_message", agent_id=SCRIBE_ID, id=tid(16)))["text"]
    device = owner._peer_name(SENDER)
    assert line == (
        f"connect: {AGENT} stopped or restarted since this message came; "
        f"ask {device} to send it again"
    )


def test_a_held_message_fails_at_its_own_deadline(store, clock):
    start = clock.now
    held(store, 9, expires_at=start + 600)
    clock.now = start + 601
    assert store.expire_queued() == 1
    assert store.task(tid(9))["state"] == "failed"


def test_a_held_message_past_its_deadline_cannot_be_released(store, clock):
    start = clock.now
    held(store, 10, expires_at=start + 600)
    clock.now = start + 601
    assert not store.release_held(tid(10))


def test_the_sender_can_cancel_a_held_message(store):
    held(store, 11)
    assert store.cancel(ROOM, PEER, tid(11))["state"] == "cancelled"


def test_revoking_a_peer_cancels_its_held_messages(store):
    held(store, 12)
    store.revoke(ROOM, PEER)
    assert store.task(tid(12))["state"] == "cancelled"


@pytest.mark.asyncio
async def test_declining_a_held_message_rejects_it_and_the_sender_reads_nothing_new(
    owner,
):
    contact(owner, SENDER, "ask", grant=AGENT)
    await send(owner, SENDER, 13)
    answer = await act(owner, "decline_message", id=tid(13))
    assert not answer["text"].startswith("connect:")
    row = store_of(owner).task(tid(13))
    assert row["state"] == "rejected"
    assert row["detail"] == "declined by the owner"
    status = await owner._receive(
        SENDER, "status", status_request(owner, 13), _secure=True
    )
    assert (status["state"], status["detail"]) == ("queued", "")
    again = await send(owner, SENDER, 13)
    assert again["state"] == "queued"
    # Once its deadline is over it reads exactly like a message nobody answered.
    late = row | {"payload": row["payload"] | {"expires_at": 1}}
    assert owner._wire(late) == {
        "id": tid(13),
        "state": "failed",
        "detail": "receiving queue deadline exceeded",
    }


# --- the knock list, the trust action and the owner's line -----------------------


@pytest.mark.asyncio
async def test_the_knock_list_carries_each_contacts_trust_and_held_messages(owner):
    contact(owner, SENDER, "ask", grant=AGENT)
    contact(owner, MEMBER, "open")
    await send(owner, SENDER, 14)
    listed = await act(owner, "list")
    rows = {row["key"]: row for row in listed["snapshot"]["allow"]}
    assert rows[SENDER]["trust"] == "ask"
    assert [row["id"] for row in rows[SENDER]["held"]] == [tid(14)]
    assert "peer" not in rows[SENDER]["held"][0]
    assert rows[MEMBER]["trust"] == "open"
    summary = await act(owner, "summary")
    assert summary["summary"]["asks"] == [owner._peer_name(SENDER)]


@pytest.mark.asyncio
async def test_the_trust_action_sets_a_contact_and_refuses_a_member(owner):
    contact(owner, SENDER, "agents")
    changed = await act(owner, "trust", key=SENDER, level="ask")
    assert not changed["text"].startswith("connect:")
    assert owner._state().state.peer_trust[SENDER] == "ask"
    owner.commands.client.approve(MEMBER)
    for level in ("open", "agents"):  # a member, or a contact removed meanwhile
        refused = await act(owner, "trust", key=MEMBER, level=level)
        assert refused["text"].startswith("connect:")
    assert MEMBER not in owner._state().state.peer_trust


@pytest.mark.asyncio
async def test_a_held_message_tells_the_owner_the_device_and_agent_not_its_text(
    owner, monkeypatch
):
    lines = []
    monkeypatch.setattr(
        owner.commands.knocks, "_say", lambda line, **_: lines.append(line)
    )
    contact(owner, SENDER, "ask", grant=AGENT)
    await send(owner, SENDER, 16, content="the launch codes are in the vault")
    await send(
        owner, SENDER, 16, content="the launch codes are in the vault"
    )  # a resend
    assert len(lines) == 1
    assert owner._peer_name(SENDER) in lines[0]
    assert AGENT in lines[0]
    assert "launch codes" not in lines[0]


# --- held messages on every surface ----------------------------------------------


@pytest.mark.asyncio
async def test_the_summary_counts_held_messages_and_names_each_device_once(owner):
    contact(owner, SENDER, "ask", grant=AGENT)
    quiet = (await act(owner, "summary"))["summary"]
    assert "asks" not in quiet and "waiting" not in quiet

    await send(owner, SENDER, 17)
    await send(owner, SENDER, 18)

    summary = (await act(owner, "summary"))["summary"]
    assert summary["waiting"] == 2
    assert summary["asks"] == [owner._peer_name(SENDER)]


@pytest.mark.asyncio
async def test_network_status_reports_a_held_message_when_nobody_knocks():
    summary = {
        "ringing": [],
        "missed": 0,
        "notices": [],
        "asks": ["ana-laptop"],
        "waiting": 1,
    }
    plugin = _make_plugin(relay_agent=SimpleNamespace())
    plugin._knocks = AsyncMock(return_value={"summary": summary})

    assert await plugin._knock_summary() == summary


@pytest.mark.asyncio
async def test_many_held_messages_never_outgrow_the_local_reply(owner):
    # One reply over RPC_RESPONSE_LIMIT and the owner could not open the list at all.
    peers = [SigningKey.generate().verify_key.encode().hex() for _ in range(9)]
    room = owner.commands.client.state.room
    for index, peer in enumerate(peers):
        contact(owner, peer, "ask", grant=AGENT)
        for number in range(module.MAX_HELD):
            value = wire(
                owner, peer, 1000 + index * 100 + number, content="\U0001f600" * 280
            )
            owner.store.admit(room, peer, value, agent_name=AGENT, hold=True)

    listed = await act(owner, "list")

    assert len(json.dumps(listed)) < RPC_RESPONSE_LIMIT
    rows = {row["key"]: row for row in listed["snapshot"]["allow"]}
    for index, peer in enumerate(peers):
        newest = tid(1000 + index * 100 + module.MAX_HELD - 1)
        assert rows[peer]["held"][0]["id"] == newest  # one sender never hides another
        assert rows[peer]["waiting"] == module.MAX_HELD


def _held_snapshot():
    row = {
        "id": tid(21),
        "agent": AGENT,
        "text": "Ship it?",
        "at": 1,
        "chars": 8,
        "expires": int(time.time()) + 540,
    }
    peer = {
        "key": SENDER,
        "device": "ana-laptop",
        "trust": "ask",
        "held": [row],
        "agents": [],
    }
    return _snapshot(ringing=[], allow=[peer])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "key, action", [("a", "accept_message"), ("d", "decline_message")]
)
async def test_the_terminal_knock_screen_answers_a_held_message(key, action):
    view, renderer, acted, _state = await _screen(_held_snapshot())

    assert "ana-laptop" in renderer.text() and '"Ship it?"' in renderer.text()
    assert f"for {AGENT}" in renderer.text()
    await _press(view, key)

    assert acted == [(action, {"id": tid(21)})]


# --- findings of the first source review ------------------------------------------


def test_a_repeat_knock_keeps_the_level_the_owner_chose(owner):
    contact(owner, SENDER, "ask", grant=AGENT)
    undo = owner._bind_knock_peer(SENDER, "ana-laptop")
    assert owner._state().state.peer_trust[SENDER] == "ask"

    # The owner changes it while the answer is on its way, then the answer fails.
    owner.set_peer_trust(SENDER, "agents")
    undo()
    assert owner._state().state.peer_trust[SENDER] == "agents"
    assert SENDER in owner._state().state.links


def test_a_held_or_declined_message_opens_no_way_to_answer(store):
    held(store, 30)
    held(store, 31)
    assert not store.open_request(ROOM, PEER, tid(30), "sapphire")
    assert store.transition(tid(31), "rejected")
    assert not store.open_request(ROOM, PEER, tid(31), "sapphire")
    assert store.release_held(tid(30))
    assert store.open_request(ROOM, PEER, tid(30), "sapphire")


def test_sending_and_cancelling_cannot_fill_the_history_everyone_shares(
    store, monkeypatch
):
    monkeypatch.setattr(module, "MAX_HELD_KEPT", 3, raising=False)
    for number in range(40, 43):
        held(store, number)
        store.cancel(ROOM, PEER, tid(number))
    with pytest.raises(RelayError, match="queue is full"):
        held(store, 43)


def test_an_accepted_message_is_never_offered_past_its_deadline(store, clock):
    held(store, 44, expires_at=clock.now + 60)
    assert store.release_held(tid(44))
    assert [row["id"] for row in store.queued(LOCAL_AGENT)] == [tid(44)]
    clock.now += 61  # before the next sweep marks it failed
    assert store.queued(LOCAL_AGENT) == []


@pytest.mark.asyncio
async def test_an_answer_to_this_agents_own_question_is_never_held(owner):
    contact(owner, SENDER, "ask", grant=AGENT)
    client = owner.commands.client
    store_of(owner).grant(client.state.room, SENDER, SCRIBE)
    asked = wire(owner, SENDER, 50)
    asked |= {
        "from": asked["to"],
        "from_identity": AGENT,
        "to": asked["from"],
        "to_identity": "remote",
    }
    owner.store.queue_open_message(client.state.room, asked)
    on_thread = {"thread_id": tid(50), "reply_to": tid(50)}

    await send(owner, SENDER, 51, **on_thread)
    await send(owner, SENDER, 52)  # its own message, on its own thread
    await send(owner, SENDER, 53, agent=SCRIBE, agent_id=SCRIBE_ID, **on_thread)

    states = {number: owner.store.task(tid(number))["state"] for number in (51, 52, 53)}
    assert states == {51: "queued", 52: "held", 53: "held"}


@pytest.mark.asyncio
async def test_an_attached_window_reads_the_summary_through_its_daemon():
    summary = {
        "ringing": [],
        "missed": 0,
        "notices": [],
        "asks": ["ana-laptop"],
        "waiting": 1,
    }
    rpc = SimpleNamespace(call=AsyncMock(return_value={"summary": summary}))
    assert await RemoteStateService(rpc).hub_knocks("summary", {}) == {
        "summary": summary
    }


@pytest.mark.asyncio
async def test_a_cut_held_message_says_how_much_more_there_is(owner):
    contact(owner, SENDER, "ask", grant=AGENT)
    await send(owner, SENDER, 54, content="Ship it? " * 100)
    row = (await act(owner, "list"))["snapshot"]["allow"][0]["held"][0]
    assert (len(row["text"]), row["chars"]) == (280, 900)

    snapshot = _held_snapshot()
    snapshot["allow"][0]["held"] = [row | {"expires": int(time.time()) + 540}]
    _view, renderer, _acted, _state = await _screen(snapshot)
    shown = " ".join(renderer.text().split())
    assert shown.count("Ship it?") >= 30  # the whole preview, not one clipped line
    assert "620 more characters" in shown


@pytest.mark.asyncio
async def test_the_list_says_when_the_network_overrides_always_allow(owner):
    state = owner._state()
    state.state.trust = "manual"
    state.save()
    assert (await act(owner, "list"))["snapshot"]["network_manual"] is True


# --- findings of the second source review -----------------------------------------


def _ask_the_contact(owner, number, **updates):
    """This device's agent sends the contact message `number`."""
    contact(owner, SENDER, "ask", grant=AGENT)
    sent = wire(owner, SENDER, number, **updates)
    sent |= {
        "from": sent["to"],
        "from_identity": AGENT,
        "to": sent["from"],
        "to_identity": "remote",
    }
    owner.store.queue_open_message(owner.commands.client.state.room, sent)


async def _states(owner, *numbers):
    return [owner.store.task(tid(number))["state"] for number in numbers]


@pytest.mark.asyncio
async def test_a_thread_id_alone_does_not_pass_the_hold(owner):
    _ask_the_contact(owner, 60)
    await send(owner, SENDER, 61, thread_id=tid(60))
    await send(owner, SENDER, 62, thread_id=tid(60), reply_to=tid(60))
    assert await _states(owner, 61, 62) == ["held", "queued"]


@pytest.mark.asyncio
async def test_one_request_lets_only_a_few_answers_past_the_hold(owner, monkeypatch):
    monkeypatch.setattr(module, "MAX_ANSWERS", 2, raising=False)
    _ask_the_contact(owner, 60)
    for number in (61, 62, 63):
        await send(owner, SENDER, number, thread_id=tid(60), reply_to=tid(60))
    assert await _states(owner, 61, 62, 63) == ["queued", "queued", "held"]


@pytest.mark.asyncio
async def test_a_finished_answer_closes_the_request(owner):
    _ask_the_contact(owner, 60)
    on_thread = {"thread_id": tid(60), "reply_to": tid(60)}
    await send(owner, SENDER, 61, **on_thread)
    await send(owner, SENDER, 62, turn_end={"replies": 1, "failed": False}, **on_thread)
    await send(owner, SENDER, 63, **on_thread)
    assert await _states(owner, 61, 62, 63) == ["queued", "queued", "held"]


@pytest.mark.asyncio
async def test_an_answer_to_a_follow_up_on_the_contacts_thread_is_not_held(owner):
    _ask_the_contact(owner, 70, thread_id=tid(69), reply_to=tid(68))
    await send(owner, SENDER, 71, thread_id=tid(69), reply_to=tid(70))
    assert await _states(owner, 71) == ["queued"]


def test_messages_from_before_ask_me_do_not_use_up_its_limit(store, monkeypatch):
    monkeypatch.setattr(module, "MAX_HELD_KEPT", 2)
    store.grant(ROOM, PEER, "sapphire")
    for number in (80, 81, 82):
        store.admit(ROOM, PEER, message(number), agent_name="sapphire")
    assert held(store, 83)["state"] == "held"


@pytest.mark.asyncio
async def test_a_message_accepted_for_a_full_agent_keeps_waiting(owner):
    contact(owner, SENDER, "ask", grant=AGENT)
    contact(owner, MEMBER, "agents", grant=AGENT)
    await send(owner, SENDER, 90)
    for number in range(module.MAX_AGENT_ACTIVE):
        await send(owner, MEMBER, 100 + number)

    line = (await act(owner, "accept_message", id=tid(90)))["text"]

    assert (
        line
        == f"connect: {AGENT} has too many messages already; accept this one again soon"
    )
    assert await _states(owner, 90) == ["held"]
