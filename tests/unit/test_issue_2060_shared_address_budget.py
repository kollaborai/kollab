"""Relay source byte budgets remain shared across sockets and workers (#2060)."""

from __future__ import annotations

import asyncio
import shutil
import socket
from types import SimpleNamespace

import pytest
from redis import asyncio as redis_package

from plugins.hub import relay_service as service
from plugins.hub.relay_backend import RedisRelayBackend, RelayBackendError, RelayLimits

NODE_ID = "a" * 32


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

    # Each peer stays under its own burst. The combined traffic exceeds one
    # peer's burst but remains valid for three clients behind the same address.
    for peer in peers:
        for _ in range(8):
            assert await service._consume_rate_token(state, peer, 100)

    # One peer still cannot exceed the configured per-client budget.
    solo = service.PeerConnection(websocket=SimpleNamespace(), source_ip=source_ip)
    solo_state = service.RelayState(
        service.RelayConfig("https://relay.example", "b" * 32, dev_in_memory=True)
    )
    solo_state.ready = True
    monkeypatch.setattr(solo_state.backend, "reserve_connection", reserve_connection)
    assert await solo_state.reserve(solo) is None
    for _ in range(20):
        assert await service._consume_rate_token(solo_state, solo, 100)
    assert not await service._consume_rate_token(solo_state, solo, 100)


@pytest.mark.asyncio
async def test_source_byte_budget_is_shared_by_relay_workers(
    tmp_path, monkeypatch
):
    redis_server = shutil.which("redis-server")
    if redis_server is None:
        pytest.skip("redis-server is unavailable")

    monkeypatch.setattr(service, "TOKEN_BUCKET_BURST", 100.0)
    monkeypatch.setattr(service, "TOKEN_BUCKET_RATE", 0.0)
    monkeypatch.setattr(service, "BYTE_BUCKET_BURST", 64 * 1024)
    monkeypatch.setattr(service, "BYTE_BUCKET_RATE", 0.0)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    redis_url = f"redis://127.0.0.1:{port}/0"
    process = await asyncio.create_subprocess_exec(
        redis_server,
        "--bind",
        "127.0.0.1",
        "--port",
        str(port),
        "--protected-mode",
        "yes",
        "--save",
        "",
        "--appendonly",
        "no",
        "--loglevel",
        "notice",
        "--logfile",
        "",
        "--dir",
        str(tmp_path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    first_redis = redis_package.Redis.from_url(redis_url, decode_responses=True)
    second_redis = redis_package.Redis.from_url(redis_url, decode_responses=True)
    try:
        assert process.stdout is not None

        async def wait_until_ready():
            while line := await process.stdout.readline():
                if b"Ready to accept connections" in line:
                    return
            pytest.fail("temporary Redis server exited before becoming ready")

        await asyncio.wait_for(wait_until_ready(), timeout=10)
        assert await first_redis.ping()

        backends = [
            RedisRelayBackend(redis_url, node_id, cluster=False, limits=RelayLimits())
            for node_id in (NODE_ID, "b" * 32)
        ]
        backends[0]._redis = first_redis
        backends[1]._redis = second_redis
        states = [
            service.RelayState(
                service.RelayConfig(
                    "https://relay.example", node_id, dev_in_memory=True
                )
            )
            for node_id in (NODE_ID, "b" * 32)
        ]
        source_ip = "192.0.2.10"
        peers = [
            service.PeerConnection(SimpleNamespace(), source_ip)
            for _ in states
        ]
        for state, backend in zip(states, backends, strict=True):
            state.backend = backend
            state.address_rate_buckets[source_ip] = service.AddressRateBucket(
                tokens=100.0, connections=1
            )

        assert await service._consume_rate_token(states[0], peers[0], 40 * 1024)
        assert not await service._consume_rate_token(states[1], peers[1], 40 * 1024)

        other_ip_peer = service.PeerConnection(SimpleNamespace(), "192.0.2.11")
        states[1].address_rate_buckets[other_ip_peer.source_ip] = (
            service.AddressRateBucket(tokens=100.0, connections=1)
        )
        assert await service._consume_rate_token(states[1], other_ip_peer, 40 * 1024)
    finally:
        await first_redis.aclose()
        await second_redis.aclose()
        if process.returncode is None:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=3)
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()


@pytest.mark.asyncio
async def test_shared_source_budget_backend_failure_fails_closed(monkeypatch):
    source_ip = "192.0.2.20"
    state = service.RelayState(
        service.RelayConfig("https://relay.example", NODE_ID, dev_in_memory=True)
    )
    peer = service.PeerConnection(SimpleNamespace(), source_ip)
    state.address_rate_buckets[source_ip] = service.AddressRateBucket(
        tokens=100.0, connections=1
    )

    async def backend_unavailable(*_args, **_kwargs):
        raise RelayBackendError("backend unavailable")

    monkeypatch.setattr(state.backend, "consume_source_byte_budget", backend_unavailable)

    with pytest.raises(RelayBackendError, match="backend unavailable"):
        await service._consume_rate_token(state, peer, 100)
