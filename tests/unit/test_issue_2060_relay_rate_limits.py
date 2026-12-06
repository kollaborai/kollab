"""Regression tests for relay throttling and client token refill jitter (#2060)."""

from __future__ import annotations

import asyncio
import secrets
from types import SimpleNamespace

import aiohttp
import pytest
import pytest_asyncio
from aiohttp.test_utils import TestClient, TestServer
from nacl.signing import SigningKey

from plugins.hub import relay_client
from plugins.hub import relay_service as service

ORIGIN = "https://relay.example"
NODE_ID = "a" * 32


@pytest_asyncio.fixture
async def relay_server():
    client = TestClient(
        TestServer(service.create_app(service.RelayConfig(ORIGIN, NODE_ID, dev_in_memory=True)))
    )
    await client.start_server()
    try:
        yield client
    finally:
        await client.close()


async def connect_peer(client: TestClient):
    signer = SigningKey.generate()
    key = signer.verify_key.encode().hex()
    room = secrets.token_hex(32)
    session = secrets.token_hex(16)
    ws = await client.ws_connect(service.WEBSOCKET_PATH)
    challenge = await ws.receive_json()
    signed = service._registration_message(ORIGIN, challenge["nonce"], key, room, session)
    await ws.send_json(
        {
            "type": "register",
            "key": key,
            "room": room,
            "session": session,
            "signature": signer.sign(signed).signature.hex(),
        }
    )
    assert (await ws.receive_json())["type"] == "registered"
    await ws.receive_json()  # peers snapshot
    return ws


@pytest.mark.asyncio
async def test_send_frame_retries_after_an_early_timer_wakeup(tmp_path, monkeypatch):
    client = relay_client.RelayClient(tmp_path / "workspace", state_dir=tmp_path / "state")
    client._ws = SimpleNamespace(closed=False, send_str=lambda _raw: asyncio.sleep(0))
    client._tokens = 0.0
    client._token_time = 100.0
    now = [100.0]
    sleeps = []
    monkeypatch.setattr(relay_client.time, "monotonic", lambda: now[0])

    async def early_once(delay):
        sleeps.append(delay)
        now[0] += max(0.0, delay - (0.001 if len(sleeps) == 1 else 0.0))

    monkeypatch.setattr(relay_client.asyncio, "sleep", early_once)

    await client._send_frame({"type": "ping"})

    assert len(sleeps) == 3
    assert sleeps[1] > 0
    assert client._tokens < 1.0


@pytest.mark.asyncio
async def test_soft_rate_limit_keeps_socket_open_for_a_legitimate_burst(
    relay_server, monkeypatch
):
    monkeypatch.setattr(service, "TOKEN_BUCKET_BURST", 1.0)
    monkeypatch.setattr(service, "TOKEN_BUCKET_RATE", 0.0)
    ws = await connect_peer(relay_server)
    state = relay_server.app["relay_state"]
    peer = next(iter(state.connections))
    peer.tokens = 1.0

    await ws.send_json({"type": "unknown", "id": "1" * 32})
    assert (await ws.receive_json())["code"] == "invalid_frame"
    await ws.send_json({"type": "unknown", "id": "2" * 32})
    limited = await ws.receive_json()

    assert limited == {"type": "error", "code": "rate_limited", "id": "2" * 32}
    assert not ws.closed
    await ws.close()


@pytest.mark.asyncio
async def test_large_frames_consume_more_server_byte_budget(relay_server, monkeypatch):
    monkeypatch.setattr(service, "TOKEN_BUCKET_BURST", 100.0)
    monkeypatch.setattr(service, "TOKEN_BUCKET_RATE", 0.0)
    monkeypatch.setattr(service, "BYTE_BUCKET_BURST", 64 * 1024, raising=False)
    monkeypatch.setattr(service, "BYTE_BUCKET_RATE", 0.0, raising=False)
    ws = await connect_peer(relay_server)
    peer = next(iter(relay_server.app["relay_state"].connections))
    peer.tokens = 100.0
    if hasattr(peer, "byte_tokens"):
        peer.byte_tokens = 64 * 1024

    small = {"type": "unknown", "id": "3" * 32}
    await ws.send_json(small)
    assert (await ws.receive_json())["code"] == "invalid_frame"

    large = {"type": "unknown", "id": "4" * 32, "padding": "x" * (service.MAX_FRAME_BYTES - 128)}
    await ws.send_json(large)
    result = await ws.receive_json()

    assert result == {"type": "error", "code": "rate_limited", "id": "4" * 32}
    await ws.close()


@pytest.mark.asyncio
async def test_address_byte_budget_is_shared_across_sockets(relay_server, monkeypatch):
    monkeypatch.setattr(service, "TOKEN_BUCKET_BURST", 100.0)
    monkeypatch.setattr(service, "TOKEN_BUCKET_RATE", 0.0)
    monkeypatch.setattr(service, "BYTE_BUCKET_BURST", 64 * 1024, raising=False)
    monkeypatch.setattr(service, "BYTE_BUCKET_RATE", 0.0, raising=False)
    first = await connect_peer(relay_server)
    second = await connect_peer(relay_server)
    peers = list(relay_server.app["relay_state"].connections)
    for peer in peers:
        peer.tokens = 100.0
        if hasattr(peer, "byte_tokens"):
            peer.byte_tokens = 64 * 1024

    padding = "x" * (40 * 1024)
    await first.send_json({"type": "unknown", "id": "5" * 32, "padding": padding})
    assert (await first.receive_json())["code"] == "invalid_frame"
    await second.send_json({"type": "unknown", "id": "6" * 32, "padding": padding})

    assert await second.receive_json() == {
        "type": "error",
        "code": "rate_limited",
        "id": "6" * 32,
    }
    await first.close()
    await second.close()


@pytest.mark.asyncio
async def test_repeated_rate_violations_close_after_the_strike_limit(
    relay_server, monkeypatch
):
    monkeypatch.setattr(service, "TOKEN_BUCKET_BURST", 2.0)
    monkeypatch.setattr(service, "TOKEN_BUCKET_RATE", 0.0)
    monkeypatch.setattr(service, "RATE_LIMIT_STRIKES", 2, raising=False)
    ws = await connect_peer(relay_server)
    peer = next(iter(relay_server.app["relay_state"].connections))
    peer.tokens = 0.0
    monkeypatch.setattr(service, "TOKEN_BUCKET_BURST", 0.0)
    monkeypatch.setattr(service, "TOKEN_BUCKET_RATE", 0.0)

    await ws.send_json({"type": "unknown", "id": "7" * 32})
    assert (await ws.receive_json())["code"] == "rate_limited"
    assert not ws.closed
    await ws.send_json({"type": "unknown", "id": "8" * 32})
    assert (await ws.receive_json())["code"] == "rate_limited"
    assert (await ws.receive()).type == aiohttp.WSMsgType.CLOSE

    assert ws.closed


@pytest.mark.asyncio
async def test_send_frame_wait_remains_cancellable(tmp_path, monkeypatch):
    client = relay_client.RelayClient(tmp_path / "workspace", state_dir=tmp_path / "state")
    client._ws = SimpleNamespace(closed=False)
    client._tokens = 0.0
    waiting = asyncio.Event()

    async def blocked_sleep(_delay):
        waiting.set()
        await asyncio.Future()

    monkeypatch.setattr(relay_client.asyncio, "sleep", blocked_sleep)
    task = asyncio.create_task(client._send_frame({"type": "ping"}))
    await waiting.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
