"""Relay lookups avoid room-wide reads and batch linked presence."""

import base64
import json
from types import SimpleNamespace

import pytest

from plugins.hub import relay_backend, relay_service
from plugins.hub.relay_backend import PeerRecord, RedisRelayBackend


def record(number, room_node="a"):
    return PeerRecord(f"{number:064x}", "1" * 32, room_node * 32, "2" * 32)


class Redis:
    def __init__(self, declarations, presence, records):
        self.declarations = declarations
        self.presence = presence
        self.records = records
        self.calls = []

    async def mget(self, keys):
        self.calls.append("mget")
        return [self.declarations.get(key, self.presence.get(key)) for key in keys]

    async def get(self, key):
        self.calls.append("get")
        return self.presence.get(key)

    async def eval(self, script, count, *args):
        self.calls.append("eval")
        assert script == relay_backend._GET_PEER
        return self.records.get((args[0], args[2]))

    def pipeline(self, transaction=False):
        assert not transaction
        redis = self

        class Pipeline:
            def __init__(self):
                self.requests = []

            def eval(self, script, count, *args):
                assert script == relay_backend._GET_PEER
                self.requests.append((args[0], args[2]))
                return self

            async def execute(self):
                redis.calls.append("pipeline")
                return [redis.records.get(pair) for pair in self.requests]

        return Pipeline()


def setup_backend():
    backend = RedisRelayBackend.__new__(RedisRelayBackend)
    backend.node_id = "a" * 32
    backend._redis = Redis({}, {}, {})
    return backend


@pytest.mark.asyncio
async def test_destination_uses_single_peer_lookup():
    backend = setup_backend()
    peer = record(1)
    room = "b" * 64
    backend._redis.records[(backend._room_keys(room)[0], peer.key)] = peer.as_json()
    state = relay_service.RelayState.__new__(relay_service.RelayState)
    state.backend = backend
    assert await state.destination(room, peer.key) == peer
    assert backend._redis.calls == ["eval"]
    assert await state.destination(room, record(2).key) is None


@pytest.mark.asyncio
async def test_same_node_forward_checks_owner_once():
    backend = RedisRelayBackend.__new__(RedisRelayBackend)
    backend.node_id = "a" * 32
    checks = 0

    async def owner_valid():
        nonlocal checks
        checks += 1
        return True

    backend.owner_valid = owner_valid
    state = relay_service.RelayState.__new__(relay_service.RelayState)
    state.backend = backend
    backend._state = state
    sent = []

    class WebSocket:
        closed = False

        async def send_str(self, value):
            sent.append(json.loads(value))

    destination = record(1)
    client = relay_service.PeerConnection(WebSocket(), "127.0.0.1")
    client.connection_id = destination.connection_id
    client.room_hash = "b" * 64
    client.key = destination.key
    client.session = destination.session
    client.announced = True
    client.speaks_knocks = False
    state.connections_by_id = {client.connection_id: client}

    route = {
        "room_hash": client.room_hash,
        "from": "c" * 64,
        "session": "d" * 32,
        "id": "e" * 32,
        "ciphertext": "YQ==",
    }
    assert await backend.forward(destination, route)
    assert checks == 1
    assert sent[0]["type"] == "message"


@pytest.mark.asyncio
async def test_room_sync_batches_shared_linked_presence():
    backend = setup_backend()
    peers = [record(i + 1) for i in range(8)]
    linked = [record(i + 100) for i in range(16)]
    room = "b" * 64
    other_room = "c" * 64
    for peer in peers:
        backend._redis.declarations[backend._link_key(peer.key)] = json.dumps(
            {"at": 1, "peers": [item.key for item in linked]}
        )
    for peer in linked:
        backend._redis.declarations[backend._link_key(peer.key)] = json.dumps(
            {"at": 1, "peers": [item.key for item in peers]}
        )
        backend._redis.presence[backend._presence_key(peer.key)] = other_room
        backend._redis.records[(backend._room_keys(other_room)[0], peer.key)] = peer.as_json()
    sent = []

    class WebSocket:
        closed = False

        async def send_str(self, value):
            sent.append(json.loads(value))

    state = relay_service.RelayState.__new__(relay_service.RelayState)
    state.backend = backend
    state.config = SimpleNamespace(node_id=backend.node_id)
    state.rooms = {room: {}}
    state.connections = set()
    state.room_snapshots = {}
    import asyncio

    state._room_sync_locks = {}
    state._room_sync_users = {}
    state._peer_update_semaphore = asyncio.Semaphore(32)
    for peer in peers:
        client = relay_service.PeerConnection(WebSocket(), "127.0.0.1")
        client.key, client.room_hash, client.session = peer.key, room, peer.session
        state.rooms[room][peer.key] = client
        state.connections.add(client)

    async def list_room(_room):
        return peers, False

    backend.list_room = list_room
    await state._sync_room(room, force=True)
    assert len(sent) == 8
    assert all(len(frame["peers"]) == 23 for frame in sent)
    assert backend._redis.calls == ["mget", "mget", "mget", "pipeline"]


def test_send_validation_does_not_decode_ciphertext(monkeypatch):
    def reject_decode(*args, **kwargs):
        raise AssertionError("decoded ciphertext allocated")

    monkeypatch.setattr(base64, "b64decode", reject_decode)
    frame = {"type": "send", "to": "a" * 64, "id": "b" * 32, "ciphertext": "YQ=="}
    assert relay_service._parse_send_shape(frame)[2] == "YQ=="
    for invalid in ("====", "YQ=A", "YQ==AAAA", "éAAA"):
        frame["ciphertext"] = invalid
        with pytest.raises(ValueError):
            relay_service._parse_send_shape(frame)
