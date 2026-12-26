"""Relay admission expiration preserves its bounds without full-table scans."""

import time

import pytest

from plugins.hub import relay_backend, relay_client
from plugins.hub.relay_backend import InMemoryBackend, RelayLimits
from tests.unit.test_relay_application_transport import Wire, encrypted


class NoScan(dict):
    def items(self):
        raise AssertionError("full-table items scan")

    def values(self):
        raise AssertionError("full-table values scan")

    def __iter__(self):
        raise AssertionError("full-table key scan")


@pytest.mark.asyncio
async def test_rate_at_capacity_and_expiry(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(relay_backend.time, "monotonic", lambda: now[0])
    backend = InMemoryBackend("node", RelayLimits())
    for i in range(relay_backend.ENROLLMENT_MAX_RATE_SOURCES):
        assert await backend.consume_enrollment_rate(str(i), limit=2, window_ms=60_000)
    backend.enrollment_rate = NoScan(backend.enrollment_rate)
    assert await backend.consume_enrollment_rate("0", limit=2, window_ms=60_000)
    assert not await backend.consume_enrollment_rate("0", limit=2, window_ms=60_000)
    assert not await backend.consume_enrollment_rate("new", limit=2, window_ms=60_000)
    assert await backend.consume_enrollment_rate("new", limit=2, window_ms=60_000, rate_scope="lookup")
    now[0] += 60
    assert await backend.consume_enrollment_rate("new", limit=2, window_ms=60_000)


@pytest.mark.asyncio
async def test_links_at_capacity_renewal_and_expiry(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(relay_backend.time, "monotonic", lambda: now[0])
    backend = InMemoryBackend("node", RelayLimits())
    for i in range(relay_backend.MAX_ACTIVE_LINK_DECLARATIONS):
        assert (await backend.sync_links(str(i), ["1" if i == 0 else "0"], issued_at=1, ttl_ms=1000))[0] == "stored"
    backend.link_declarations = NoScan(backend.link_declarations)
    assert "1" in await backend.linked_keys("0")
    assert (await backend.sync_links("new", ["0"], issued_at=1, ttl_ms=1000))[0] == "capacity"
    assert (await backend.sync_links("1", ["0"], issued_at=2, ttl_ms=3000))[0] == "stored"
    assert (await backend.sync_links("1", [], issued_at=1, ttl_ms=1000))[0] == "stale"
    now[0] += 1
    assert (await backend.sync_links("new", ["1"], issued_at=1, ttl_ms=1000))[0] == "stored"
    assert await backend.is_linked("1", "new") is False
    assert backend.link_declarations["1"][0] == 2
    assert (await backend.sync_links("1", [], issued_at=3, ttl_ms=1000))[0] == "stored"
    assert (await backend.sync_links("1", ["new"], issued_at=2, ttl_ms=1000))[0] == "stale"


@pytest.mark.asyncio
async def test_replay_at_capacity_and_expiration(tmp_path, monkeypatch):
    wire = Wire()
    left = relay_client.RelayClient(tmp_path / "left", state_dir=tmp_path / "state-left")
    right = relay_client.RelayClient(tmp_path / "right", state_dir=tmp_path / "state-right")
    right.state.room = left.state.room
    for client in (left, right):
        wire.add(client)
    right.approve(left.public_key)
    right._peers[left.public_key] = left._session_id
    now = int(time.time())
    monkeypatch.setattr(relay_client.time, "time", lambda: now)
    try:
        first = encrypted(left, right, "unknown", {})
        await right._receive_encrypted(first)
        for _ in range(relay_client.MAX_REPLAY - 1):
            await right._receive_encrypted(encrypted(left, right, "unknown", {}))
        right._replay = NoScan(right._replay)
        with pytest.raises(relay_client.RelayError, match="replay"):
            await right._receive_encrypted(first)
        with pytest.raises(relay_client.RelayError, match="capacity"):
            await right._receive_encrypted(encrypted(left, right, "unknown", {}))
        monkeypatch.setattr(relay_client.time, "time", lambda: now + 31)
        await right._receive_encrypted(encrypted(left, right, "unknown", {}))
    finally:
        await wire.close()
