"""Recent contact messages (#3074): what contacts sent, and what became of it."""

from __future__ import annotations

import asyncio
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.panels import connect as connect_panel
from kollabor.state.handlers import register_state_handlers
from kollabor.state.remote import RemoteStateService
from kollabor_rpc import RpcRequest, RpcServer
from plugins.hub import relay_agent as relay_agent_module
from plugins.hub.relay_conversations import (
    ConversationRejection,
    ConversationStore,
    RelayAddress,
)
from tests.unit import test_relay_agent_bridge as bridge_tests
from tests.unit.test_panels_connect import KNOCKS_SNAPSHOT, Hub

# The two-node network from test_relay_agent_bridge, for the tests that go through
# the real receive path and the relay's knocks RPC.
bridges = bridge_tests.bridges

LOCAL = "a" * 64
PEER = "b" * 64
ROOM = "c" * 64
WORKSPACE = "d" * 32
REMOTE_WORKSPACE = "e" * 32
OTHER_PEER = "1" * 64
LOCAL_AGENT = "local-session"
REMOTE_AGENT = "remote-session"
DAY = 86400
MESSAGE = "3" * 32
KNOCKS = connect_panel.PANELS["connect-knocks"]


def addr(key: str = LOCAL, workspace: str = WORKSPACE, agent: str = LOCAL_AGENT) -> str:
    return str(RelayAddress(key, workspace, agent))


def message(number: int = 1, peer: str = PEER, **updates: object) -> dict:
    value = {
        "id": f"{number:032x}",
        "thread_id": f"{number:032x}",
        "reply_to": "",
        "from": addr(peer, REMOTE_WORKSPACE, REMOTE_AGENT),
        "to": addr(),
        "from_identity": "remote",
        "from_coordinator": False,
        "to_identity": "sapphire",
        "to_coordinator": False,
        "content": f"message {number}",
        "kind": "message",
        "expires_at": int(time.time()) + 600,
    }
    value.update(updates)
    return value


@pytest.fixture
def store(tmp_path: Path) -> ConversationStore:
    root = tmp_path / "network"
    root.mkdir(mode=0o700)
    store = ConversationStore(root, WORKSPACE)
    store.grant(ROOM, PEER, "sapphire")
    return store


def admit(store: ConversationStore, value: dict | None = None, *, peer: str = PEER):
    return store.admit(ROOM, peer, value or message(), agent_name="sapphire")


def db(store: ConversationStore, sql: str, params: tuple = ()) -> list:
    """Read or change the ledger directly; the tests use it to set message times."""
    connection = sqlite3.connect(store.path)
    try:
        with connection:
            return connection.execute(sql, params).fetchall()
    finally:
        connection.close()


def count(store: ConversationStore, table: str) -> int:
    return db(store, f"SELECT count(*) FROM {table}")[0][0]


def set_created(store: ConversationStore, table: str, message_id: str, when: int):
    db(store, f"UPDATE {table} SET created=? WHERE id=?", (when, message_id))


@pytest.mark.parametrize(
    ("state", "outcome"),
    [
        ("queued", "waiting"),
        ("delivered", "delivered"),
        ("running", "delivered"),
        ("waiting_answer", "delivered"),
        ("reply_pending", "delivered"),
        ("completed", "delivered"),
        ("rejected", "declined"),
        ("failed", "ended"),
        ("cancelled", "ended"),
        ("interrupted", "ended"),
    ],
)
def test_each_task_state_has_its_outcome(store, state, outcome):
    admit(store)
    if state != "queued":
        assert store.transition(message()["id"], state)
    rows = store.recent_from_contacts(ROOM, [PEER])
    assert [(row["id"], row["outcome"]) for row in rows] == [(message()["id"], outcome)]


def test_a_refusal_is_listed_as_refused(store):
    store.note_refused(ROOM, PEER, message(7), "sapphire")
    rows = store.recent_from_contacts(ROOM, [PEER])
    assert [(row["id"], row["agent"], row["outcome"]) for row in rows] == [
        (message(7)["id"], "sapphire", "refused")
    ]


def test_a_state_the_mapping_does_not_know_is_shown(store):
    admit(store)
    db(store, "UPDATE tasks SET state='mystery'")
    rows = store.recent_from_contacts(ROOM, [PEER])
    assert [row["outcome"] for row in rows] == ["unknown:mystery"]


def test_newest_first_by_time_received_and_at_most_20(store):
    now = int(time.time())
    for number in range(1, 26):
        admit(store, message(number))
        store.transition(message(number)["id"], "delivered")
        set_created(store, "tasks", message(number)["id"], now - 100 + number)
    rows = store.recent_from_contacts(ROOM, [PEER])
    assert [row["id"] for row in rows] == [message(n)["id"] for n in range(25, 5, -1)]


def test_messages_and_refusals_are_ordered_by_time_received(store):
    now = int(time.time())
    admit(store, message(1))
    set_created(store, "tasks", message(1)["id"], now - 30)
    store.note_refused(ROOM, PEER, message(2), "sapphire")
    set_created(store, "contact_refusals", message(2)["id"], now - 20)
    admit(store, message(3))
    set_created(store, "tasks", message(3)["id"], now - 10)
    rows = store.recent_from_contacts(ROOM, [PEER])
    assert [row["id"] for row in rows] == [
        message(3)["id"],
        message(2)["id"],
        message(1)["id"],
    ]


def test_the_list_cuts_text_to_280_characters_and_the_full_read_has_it_all(store):
    text = "é" * 300
    admit(store, message(1, content=text))
    assert store.recent_from_contacts(ROOM, [PEER])[0]["text"] == "é" * 280
    assert store.contact_message(ROOM, [PEER], message(1)["id"]) == text


def test_only_contacts_are_listed_and_read(store):
    store.grant(ROOM, OTHER_PEER, "sapphire")
    admit(store, message(1))
    admit(store, message(2, peer=OTHER_PEER), peer=OTHER_PEER)
    rows = store.recent_from_contacts(ROOM, [PEER])
    assert [row["id"] for row in rows] == [message(1)["id"]]
    assert store.contact_message(ROOM, [PEER], message(2)["id"]) is None
    assert store.recent_from_contacts(ROOM, []) == []
    assert store.contact_message(ROOM, [], message(1)["id"]) is None


def test_a_refused_message_is_listed_and_still_refused(store):
    store.revoke(ROOM, PEER, "sapphire")
    with pytest.raises(ConversationRejection) as refused:
        admit(store, message(1))
    assert refused.value.reason == "not_authorized"
    store.note_refused(ROOM, PEER, message(1), "sapphire")
    assert count(store, "tasks") == 0
    rows = store.recent_from_contacts(ROOM, [PEER])
    assert [row["outcome"] for row in rows] == ["refused"]


def test_a_refused_text_is_kept_whole(store):
    store.note_refused(ROOM, PEER, message(1, content="y" * 5000), "sapphire")
    assert store.contact_message(ROOM, [PEER], message(1)["id"]) == "y" * 5000


def test_a_flood_from_one_peer_keeps_its_newest_20_and_admit_still_accepts(store):
    for number in range(1, 501):
        store.note_refused(ROOM, PEER, message(number), "sapphire")
    assert count(store, "contact_refusals") == 20
    kept = store.recent_from_contacts(ROOM, [PEER], limit=100)
    assert {row["id"] for row in kept} == {message(n)["id"] for n in range(481, 501)}
    receipt = admit(store, message(900))
    assert receipt == {"id": message(900)["id"], "state": "queued", "duplicate": False}


def test_the_refusal_table_is_capped_at_200_across_peers(store):
    for index in range(11):
        peer = f"{index + 2:064x}"
        for number in range(25):
            store.note_refused(ROOM, peer, message(1000 * index + number), "sapphire")
    assert count(store, "contact_refusals") == 200


def test_a_repeated_refused_id_does_not_fail(store):
    store.note_refused(ROOM, PEER, message(1), "sapphire")
    store.note_refused(ROOM, PEER, message(1), "sapphire")
    assert count(store, "contact_refusals") == 1


def test_the_same_id_allowed_later_is_accepted_and_shows_once(store):
    store.revoke(ROOM, PEER, "sapphire")
    with pytest.raises(ConversationRejection):
        admit(store, message(1))
    store.note_refused(ROOM, PEER, message(1), "sapphire")
    store.grant(ROOM, PEER, "sapphire")
    assert admit(store, message(1))["state"] == "queued"
    store.transition(message(1)["id"], "delivered")
    rows = store.recent_from_contacts(ROOM, [PEER])
    assert [(row["id"], row["outcome"]) for row in rows] == [
        (message(1)["id"], "delivered")
    ]


def test_messages_and_refusals_older_than_a_day_are_not_listed(store):
    now = int(time.time())
    store.note_refused(ROOM, PEER, message(1), "sapphire")
    set_created(store, "contact_refusals", message(1)["id"], now - DAY - 10)
    admit(store, message(2))
    set_created(store, "tasks", message(2)["id"], now - DAY - 10)
    assert store.recent_from_contacts(ROOM, [PEER]) == []
    store.note_refused(ROOM, PEER, message(3), "sapphire")
    assert count(store, "contact_refusals") == 1


def _wire(sender, receiver, number: int = 1) -> dict:
    """A message as `sender` puts it on the wire for `receiver`'s sapphire agent."""
    return {
        "id": f"{number:032x}",
        "thread_id": f"{number:032x}",
        "reply_to": "",
        "from": bridge_tests.address(sender),
        "to": bridge_tests.address(receiver),
        "from_identity": "sapphire",
        "from_coordinator": False,
        "to_identity": "sapphire",
        "to_coordinator": False,
        "content": f"status of job {number}",
        "kind": "message",
        "expires_at": int(time.time()) + 300,
    }


@pytest.mark.asyncio
async def test_a_refused_contact_message_is_listed_and_still_refused(bridges):
    members, _ = bridges
    (left, _, _, _), (right, _, _, _) = members
    left_key = left.commands.client.public_key
    right.set_peer_link(left_key)
    payload = _wire(left, right)
    with pytest.raises(ConversationRejection) as refused:
        await right._receive(left_key, "message", payload, _secure=True)
    assert refused.value.reason == "not_authorized"
    result = await right._rpc_knocks(
        {"agent_id": right.identity.agent_id, "action": "list", "args": {}}
    )
    snapshot = result["snapshot"]
    assert snapshot["recent_error"] is False
    (row,) = snapshot["recent"]
    assert set(row) == {"id", "key", "device", "agent", "text", "at", "outcome"}
    assert row["key"] == left_key
    assert (row["id"], row["device"], row["agent"], row["text"], row["outcome"]) == (
        payload["id"],
        right._peer_name(left_key),
        "sapphire",
        payload["content"],
        "refused",
    )


@pytest.mark.asyncio
async def test_message_action_is_none_for_a_member_device_and_full_for_a_contact(
    bridges,
):
    members, _ = bridges
    (left, _, _, _), (right, _, _, _) = members
    left_key = left.commands.client.public_key
    payload = _wire(left, right, number=2)
    right.store.admit(
        right.commands.client.state.room,
        left_key,
        payload,
        agent_name="sapphire",
        require_grant=False,
    )
    params = {
        "agent_id": right.identity.agent_id,
        "action": "message",
        "args": {"id": payload["id"]},
    }
    assert await right._rpc_knocks(params) == {"message": None}
    right.set_peer_link(left_key)
    assert await right._rpc_knocks(params) == {
        "message": {"id": payload["id"], "text": payload["content"]}
    }


@pytest.mark.asyncio
async def test_a_database_error_leaves_the_rest_of_the_snapshot(bridges, monkeypatch):
    members, _ = bridges
    (_, _, _, _), (right, _, _, _) = members

    def locked(*_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(right.store, "recent_from_contacts", locked)
    result = await right._rpc_knocks(
        {"agent_id": right.identity.agent_id, "action": "list", "args": {}}
    )
    snapshot = result["snapshot"]
    assert snapshot["recent"] == [] and snapshot["recent_error"] is True
    assert "ringing" in snapshot and "allow" in snapshot


@pytest.mark.asyncio
async def test_knocks_lets_the_message_reply_through_its_filter(bridges, monkeypatch):
    members, _ = bridges
    (_, _, _, _), (right, _, _, _) = members
    reply = {"message": {"id": MESSAGE, "text": "the whole text"}}

    async def daemon(_socket, method, _params, **_kwargs):
        assert method == "relay.knocks"
        return {**reply, "stray": "dropped"}

    monkeypatch.setattr(right, "commands", None)
    monkeypatch.setattr(right, "_ensure_owner", AsyncMock())
    monkeypatch.setattr(right.owner, "owner", lambda: {"socket_path": "/unused.sock"})
    monkeypatch.setattr(right, "_auth", lambda: None)
    monkeypatch.setattr(relay_agent_module, "local_relay_rpc", daemon)
    result = await right.knocks(
        "message", {"id": MESSAGE}, source_agent=right.identity.agent_id
    )
    assert result == reply


def _describe(hub: Hub) -> dict:
    return asyncio.run(KNOCKS.describe(hub, {}))


def test_the_card_carries_the_recent_rows_and_their_outcome():
    row = {
        "id": MESSAGE,
        "key": PEER,
        "device": "friend-desk",
        "agent": "sapphire",
        "text": "hi",
        "at": 1_800_000_000,
        "outcome": "refused",
    }
    hub = Hub(knocks={**KNOCKS_SNAPSHOT, "recent": [row], "recent_error": False})
    data = _describe(hub)["knocks"]
    assert data["recent"] == [row] and data["recent_error"] is False


def test_the_card_says_when_recent_failed_and_still_draws_the_rest():
    hub = Hub(knocks={**KNOCKS_SNAPSHOT, "recent": [], "recent_error": True})
    data = _describe(hub)["knocks"]
    assert data["recent"] == [] and data["recent_error"] is True
    assert data["mode"] == KNOCKS_SNAPSHOT["mode"]


class _Reply:
    """Stands in for the hub: every knock call gets `reply`."""

    def __init__(self, reply: dict):
        self.reply = reply
        self.calls: list[tuple[str, dict]] = []

    async def hub_knocks(self, action: str, args: dict) -> dict:
        self.calls.append((action, args))
        return self.reply


def test_message_returns_the_full_text_of_one_row():
    ctx = _Reply({"message": {"id": MESSAGE, "text": "the whole text"}})
    result = asyncio.run(KNOCKS.act(ctx, "message", {"id": MESSAGE}))
    assert result["ok"] is True and result["message"] == "the whole text"
    assert ctx.calls == [("message", {"id": MESSAGE})]


def test_message_says_so_once_it_is_gone():
    ctx = _Reply({"message": None})
    result = asyncio.run(KNOCKS.act(ctx, "message", {"id": MESSAGE}))
    assert result["ok"] is False
    assert result["message"] == "This message is no longer kept."


@pytest.mark.asyncio
@pytest.mark.parametrize("found", [{"id": MESSAGE, "text": "the whole text"}, None])
async def test_a_window_attached_to_a_daemon_can_open_one_message(found):
    reply = {"message": found}
    server = RpcServer()
    register_state_handlers(
        server, SimpleNamespace(hub_knocks=AsyncMock(return_value=reply))
    )
    params = {"action": "message", "args": {"id": MESSAGE}}

    answer = await server.handle_request(
        RpcRequest(request_id="r", method="state.hub_knocks", params=params)
    )
    remote = RemoteStateService(SimpleNamespace(call=AsyncMock(return_value=reply)))

    assert answer.result == reply
    assert await remote.hub_knocks("message", {"id": MESSAGE}) == reply


def test_a_refused_text_is_deleted_after_a_day_even_with_no_new_message(store):
    store.note_refused(ROOM, PEER, message(1), "sapphire")
    set_created(store, "contact_refusals", message(1)["id"], int(time.time()) - DAY - 1)

    store.expire_queued()  # the relay owner's own sweep, every few seconds

    assert count(store, "contact_refusals") == 0


def test_a_message_held_for_the_owner_says_so(store):
    store.admit(ROOM, PEER, message(3), agent_name="sapphire", hold=True)
    assert store.recent_from_contacts(ROOM, [PEER])[0]["outcome"] == "held"
