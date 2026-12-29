"""Compare full-table and small-table relay operation costs."""

import time

import pytest

from plugins.hub import relay_backend, relay_client
from plugins.hub.relay_backend import InMemoryBackend, RelayLimits
from tests.unit.test_relay_application_transport import Wire, encrypted


@pytest.mark.asyncio
async def test_link_lookup_timing_at_capacity(monkeypatch):
    monkeypatch.setattr(time, "monotonic", lambda: 100.0)
    small = InMemoryBackend("node", RelayLimits())
    full = InMemoryBackend("node", RelayLimits())
    for backend in (small, full):
        await backend.sync_links("0", ["1"], issued_at=1, ttl_ms=60_000)
        await backend.sync_links("1", ["0"], issued_at=1, ttl_ms=60_000)
    for i in range(2, relay_backend.MAX_ACTIVE_LINK_DECLARATIONS):
        await full.sync_links(str(i), ["0"], issued_at=1, ttl_ms=60_000)

    async def elapsed(backend):
        start = time.perf_counter()
        for _ in range(1000):
            assert await backend.linked_keys("0") == ["1"]
        return time.perf_counter() - start

    baseline = await elapsed(small)
    assert await elapsed(full) < max(0.1, baseline * 50)


@pytest.mark.asyncio
async def test_replay_lookup_timing_at_capacity(tmp_path, monkeypatch):
    wire = Wire()
    left = relay_client.RelayClient(tmp_path / "left", state_dir=tmp_path / "state-left")
    small = relay_client.RelayClient(tmp_path / "small", state_dir=tmp_path / "state-small")
    full = relay_client.RelayClient(tmp_path / "full", state_dir=tmp_path / "state-full")
    for client in (small, full):
        client.state.room = left.state.room
    for client in (left, small, full):
        wire.add(client)
    for client in (small, full):
        client.approve(left.public_key)
        client._peers[left.public_key] = left._session_id
    now = int(time.time())
    monkeypatch.setattr(time, "time", lambda: now)
    try:
        small_frame = encrypted(left, small, "unknown", {})
        full_frame = encrypted(left, full, "unknown", {})
        await small._receive_encrypted(small_frame)
        await full._receive_encrypted(full_frame)
        for _ in range(relay_client.MAX_REPLAY - 1):
            await full._receive_encrypted(encrypted(left, full, "unknown", {}))

        async def elapsed(client, frame):
            start = time.perf_counter()
            for _ in range(200):
                with pytest.raises(relay_client.RelayError, match="replay"):
                    await client._receive_encrypted(frame)
            return time.perf_counter() - start

        baseline = await elapsed(small, small_frame)
        assert await elapsed(full, full_frame) < max(1.0, baseline * 20)
    finally:
        await wire.close()
