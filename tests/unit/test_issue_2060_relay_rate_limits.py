"""Regression tests for relay throttling and client token refill jitter (#2060)."""

from __future__ import annotations

import asyncio
import secrets
from types import SimpleNamespace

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

    assert len(sleeps) == 2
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
