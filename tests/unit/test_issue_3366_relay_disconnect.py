"""Dead sockets must not lock a relay room during a roster push (#3366)."""

import asyncio
import json

import pytest

from plugins.hub.relay_service import PeerConnection, RelayConfig, RelayState


class Socket:
    closed = False

    def __init__(self, dead=False):
        self.dead = dead
        self.messages = []

    async def send_str(self, message):
        if self.dead:
            raise ConnectionResetError("connection closed")
        self.messages.append(json.loads(message))

    async def close(self, **_kwargs):
        self.closed = True


@pytest.mark.asyncio
@pytest.mark.parametrize("dead_count", [1, 2, 3])
async def test_room_recovers_after_failed_roster_push(dead_count):
    state = RelayState(
        RelayConfig(origin="https://relay.test", node_id="a" * 32, dev_in_memory=True)
    )
    await state.backend.start(state)
    state.ready = True

    async def join(key, socket):
        client = PeerConnection(socket, "127.0.0.1")
        assert await state.reserve(client) is None
        error, records = await state.register(client, room_hash="room", key=key, session="s")
        assert error is None
        return client, records

    dead = []
    for index in range(dead_count):
        client, _ = await join(str(index) * 64, Socket(dead=True))
        client.announced = True
        state.rooms.setdefault("room", {})[client.key] = client
        dead.append(client)
    healthy_socket = Socket()
    healthy, _ = await join("f" * 64, healthy_socket)
    healthy.announced = True
    state.rooms.setdefault("room", {})[healthy.key] = healthy

    async with asyncio.timeout(5):
        await state.room_changed("room")
        assert set(state.rooms["room"].values()) == {healthy}
        assert all(peer not in state.connections for peer in dead)
        assert healthy_socket.messages[-1] == {"type": "peers", "peers": []}
        rejoined, records = await join(dead[0].key, Socket())
        await state.activate(rejoined, records)
        assert set(state.rooms["room"].values()) == {healthy, rejoined}
        assert healthy_socket.messages[-1]["peers"] == [
            {"key": rejoined.key, "session": "s"}
        ]
    await state.backend.close()
