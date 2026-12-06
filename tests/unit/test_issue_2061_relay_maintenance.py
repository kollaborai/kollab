"""Relay maintenance must remain available around stalled peer sockets (#2061)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer

from plugins.hub import relay_service
from plugins.hub.relay_backend import PeerRecord
from plugins.hub.relay_service import PeerConnection, RelayState
from tests.unit.test_relay_links import Device, NODE_ID, ORIGIN, link


class _Socket:
    async def send_str(self, _message: str) -> None:
        return None

    async def close(self, **_kwargs: object) -> None:
        return None


@pytest.mark.asyncio
async def test_room_sync_updates_healthy_sibling_while_disconnect_stalls(monkeypatch):
    state = object.__new__(RelayState)
    slow = PeerConnection(_Socket(), "127.0.0.1", room_hash="room", key="a")
    healthy = PeerConnection(_Socket(), "127.0.0.1", room_hash="room", key="b")
    state.rooms = {"room": {"a": slow, "b": healthy}}
    state.connections = {slow, healthy}
    state.room_snapshots = {}
    state._room_sync_locks = {}
    state._room_sync_users = {}
    state._peer_update_semaphore = asyncio.Semaphore(32)
    state.config = SimpleNamespace(node_id="node")
    state.backend = SimpleNamespace()
    state.linked_entries = _empty_links

    disconnected = asyncio.Event()
    release_disconnect = asyncio.Event()
    sibling_updated = asyncio.Event()

    async def stalled_disconnect(_state, _peer):
        disconnected.set()
        await release_disconnect.wait()

    async def send_json(peer, _payload):
        if peer is slow:
            return False
        sibling_updated.set()
        return True

    async def peer_records(_room):
        return ([PeerRecord("a", "session-a", "node", "a")], [])

    state.backend.list_room = peer_records
    monkeypatch.setattr(relay_service, "_send_json", send_json)
    monkeypatch.setattr(relay_service, "_disconnect_peer", stalled_disconnect)

    sync = asyncio.create_task(state._sync_room("room", force=True))
    try:
        await disconnected.wait()
        assert sibling_updated.is_set(), (
            "a stalled peer disconnect prevented its healthy room sibling "
            "from receiving the peers snapshot"
        )
    finally:
        release_disconnect.set()
        await sync


@pytest.mark.asyncio
async def test_disconnect_peer_caps_websocket_close_at_one_second():
    closing = asyncio.Event()

    class StalledSocket(_Socket):
        async def close(self, **_kwargs: object) -> None:
            closing.set()
            await asyncio.Event().wait()

    state = object.__new__(RelayState)
    state.release = _release_peer
    peer = PeerConnection(StalledSocket(), "127.0.0.1")

    await asyncio.wait_for(relay_service._disconnect_peer(state, peer), timeout=2)
    assert closing.is_set()


@pytest.mark.asyncio
async def test_backend_health_keeps_its_ten_second_cadence(monkeypatch):
    state = object.__new__(RelayState)
    state.shutting_down = False
    checks = 0
    delays = []
    real_sleep = asyncio.sleep

    async def health():
        nonlocal checks
        checks += 1
        if checks == 2:
            state.shutting_down = True
        return True

    async def advance_clock(delay):
        delays.append(delay)
        await real_sleep(0)

    state.backend = SimpleNamespace(health=health)
    monkeypatch.setattr(relay_service.asyncio, "sleep", advance_clock)

    await state._maintain_health()

    assert checks == 2
    assert len(delays) == 2
    assert delays[0] == pytest.approx(10, abs=1e-3)


@pytest.mark.asyncio
async def test_disconnect_refreshes_a_linked_peer_snapshot(monkeypatch):
    monkeypatch.setattr(relay_service, "ENROLLMENT_RATE_LIMIT", 1000)
    config = relay_service.RelayConfig(ORIGIN, NODE_ID, dev_in_memory=True)
    client = TestClient(TestServer(relay_service.create_app(config)))
    await client.start_server()
    devices: list[Device] = []
    try:
        ana = await Device(client).connect()
        devices.append(ana)
        marco = await Device(client).connect()
        devices.append(marco)
        await link(ana, marco)

        await marco.disconnect()
        await ana.until(lambda: not ana.sees(marco))
    finally:
        for device in devices:
            await device.disconnect()
        await client.close()


async def _empty_links(_key: str, _room_keys: frozenset[str]):
    return []


async def _release_peer(_peer: PeerConnection) -> None:
    return None
