"""Shared relay source addresses must not combine peers' send budgets (#2060)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from plugins.hub import relay_service as service


@pytest.mark.asyncio
async def test_peers_sharing_an_address_keep_individual_send_budgets(monkeypatch):
    monkeypatch.setattr(service, "TOKEN_BUCKET_BURST", 20.0)
    monkeypatch.setattr(service, "TOKEN_BUCKET_RATE", 0.0)
    monkeypatch.setattr(service, "BYTE_BUCKET_BURST", 1024 * 1024)
    monkeypatch.setattr(service, "BYTE_BUCKET_RATE", 0.0)
    now = [100.0]
    monkeypatch.setattr(service, "time", SimpleNamespace(monotonic=lambda: now[0]))

    source_ip = "127.0.0.1"
    peers = [
        service.PeerConnection(websocket=SimpleNamespace(), source_ip=source_ip)
        for _ in range(3)
    ]
    state = service.RelayState(
        service.RelayConfig("https://relay.example", "a" * 32, dev_in_memory=True)
    )
    state.ready = True

    async def reserve_connection(_connection_id, _source_ip):
        return "reserved"

    monkeypatch.setattr(state.backend, "reserve_connection", reserve_connection)
    for peer in peers:
        assert await state.reserve(peer) is None

    # Each peer sends eight frames, well within its own 20-frame burst. Together
    # they exceed one peer's share of the shared address budget.
    for peer in peers:
        for _ in range(8):
            assert service._consume_rate_token(state, peer, 100)

    # One peer still cannot exceed the configured per-client budget.
    solo = service.PeerConnection(websocket=SimpleNamespace(), source_ip=source_ip)
    solo_state = service.RelayState(
        service.RelayConfig("https://relay.example", "b" * 32, dev_in_memory=True)
    )
    solo_state.ready = True
    monkeypatch.setattr(solo_state.backend, "reserve_connection", reserve_connection)
    assert await solo_state.reserve(solo) is None
    for _ in range(20):
        assert service._consume_rate_token(solo_state, solo, 100)
    assert not service._consume_rate_token(solo_state, solo, 100)
