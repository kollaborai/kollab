"""Regression tests for relay throttling and client token refill jitter (#2060)."""

from __future__ import annotations

import asyncio
import secrets
import time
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
PEER_KEY = "b" * 64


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
async def test_idle_time_refills_before_sending_the_next_burst(
    tmp_path, monkeypatch
):
    client = relay_client.RelayClient(tmp_path / "workspace", state_dir=tmp_path / "state")
    sent_at = []
    now = [105.0]
    sleep_after_sends = []

    async def send_str(_raw):
        sent_at.append(now[0])

    async def record_sleep(delay):
        sleep_after_sends.append(len(sent_at))
        now[0] += delay

    client._ws = SimpleNamespace(closed=False, send_str=send_str)
    client._tokens = relay_client.SEND_BURST
    client._token_time = 100.0
    monkeypatch.setattr(relay_client.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(relay_client.asyncio, "sleep", record_sleep)

    for index in range(28):
        await client._send_frame({"type": "ping", "sequence": index})

    assert sleep_after_sends[0] == relay_client.SEND_BURST
    assert len(sent_at) == 28


@pytest.mark.asyncio
async def test_five_seconds_idle_does_not_double_the_relay_send_burst(
    relay_server, tmp_path
):
    ws = await connect_peer(relay_server)
    client = relay_client.RelayClient(
        tmp_path / "workspace", state_dir=tmp_path / "state"
    )
    client._ws = ws
    client._tokens = relay_client.SEND_BURST
    client._token_time = time.monotonic() - 5.0

    for index in range(28):
        await client._send_frame({"type": "unknown", "sequence": index})

    errors = [await ws.receive_json() for _ in range(28)]
    assert all(error == {"type": "error", "code": "invalid_frame"} for error in errors)
    assert not ws.closed
    await ws.close()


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


@pytest.mark.asyncio
async def test_raw_send_rejection_is_delivered_to_its_owner(tmp_path, monkeypatch):
    client = relay_client.RelayClient(tmp_path / "workspace", state_dir=tmp_path / "state")
    message_id = "c" * 32
    rejected = []
    knocks = []
    sent = []

    async def send_frame(payload, *, before_send=None):
        sent.append(payload)

    monkeypatch.setattr(client, "_send_frame", send_frame)
    monkeypatch.setattr(client, "_dispatch_knock", knocks.append)

    await client.send_raw_ciphertext(
        PEER_KEY,
        "Y2lwaGVydGV4dA==",
        message_id=message_id,
        on_error=rejected.append,
    )
    await client._apply_frame(
        {"type": "error", "code": "rate_limited", "id": message_id}
    )

    assert sent[0]["id"] == message_id
    assert rejected == ["rate_limited"]
    assert knocks == []


@pytest.mark.asyncio
async def test_raw_send_rejection_is_correlated_after_an_ambiguous_timeout(
    tmp_path, monkeypatch
):
    client = relay_client.RelayClient(
        tmp_path / "workspace", state_dir=tmp_path / "state"
    )
    client._state = "online"
    client.state.approvals.append(PEER_KEY)
    client._peers[PEER_KEY] = "f" * 32
    message_id = "9" * 32
    rejected = []
    transmitted = []

    async def timeout_after_write(payload, *, before_send=None):
        if before_send is not None:
            await before_send()
        transmitted.append(payload)
        raise TimeoutError("flow-control drain timed out after write")

    monkeypatch.setattr(client, "_send_frame", timeout_after_write)

    with pytest.raises(TimeoutError, match="after write"):
        await client.send_raw_ciphertext(
            PEER_KEY,
            "Y2lwaGVydGV4dA==",
            message_id=message_id,
            on_error=rejected.append,
        )

    assert transmitted[0]["id"] == message_id
    assert message_id in client._raw_send_error_handlers
    await client._apply_frame(
        {"type": "error", "code": "rate_limited", "id": message_id}
    )

    assert rejected == ["rate_limited"]
    assert client._counts["unmatched_send_errors"] == 0


@pytest.mark.asyncio
async def test_raw_send_drops_owner_when_transport_send_never_starts(
    tmp_path, monkeypatch
):
    client = relay_client.RelayClient(
        tmp_path / "workspace", state_dir=tmp_path / "state"
    )
    message_id = "a" * 32

    async def fail_before_write(_payload, *, before_send=None):
        if before_send is not None:
            await before_send()

    monkeypatch.setattr(client, "_send_frame", fail_before_write)

    with pytest.raises(relay_client.RelayError, match="session changed"):
        await client.send_raw_ciphertext(
            PEER_KEY,
            "Y2lwaGVydGV4dA==",
            message_id=message_id,
            on_error=lambda _code: None,
        )

    assert message_id not in client._raw_send_error_handlers


@pytest.mark.asyncio
async def test_unmatched_rate_limit_error_is_not_classified_as_a_knock(
    tmp_path, monkeypatch
):
    client = relay_client.RelayClient(tmp_path / "workspace", state_dir=tmp_path / "state")
    knocks = []
    monkeypatch.setattr(client, "_dispatch_knock", knocks.append)

    await client._apply_frame(
        {"type": "error", "code": "rate_limited", "id": "d" * 32}
    )

    assert knocks == []
    assert client._counts["unmatched_send_errors"] == 1


@pytest.mark.parametrize("frame_type", ["knock", "knock_answer"])
@pytest.mark.asyncio
async def test_tracked_knock_rate_limit_is_reported_as_busy(
    frame_type, tmp_path, monkeypatch
):
    client = relay_client.RelayClient(tmp_path / "workspace", state_dir=tmp_path / "state")
    knock_id = "e" * 32
    sent = []
    knocks = []

    async def send_frame(payload, *, before_send=None):
        sent.append(payload)

    monkeypatch.setattr(client, "_send_frame", send_frame)
    monkeypatch.setattr(client, "_dispatch_knock", knocks.append)
    if frame_type == "knock":
        await client.send_knock(PEER_KEY, knock_id, {}, "ciphertext")
    else:
        await client.send_knock_answer(knock_id, {}, "ciphertext")

    await client._apply_frame(
        {"type": "error", "code": "rate_limited", "id": knock_id}
    )

    assert sent[0]["type"] == frame_type
    assert knocks == [{"type": "knock_result", "id": knock_id, "result": "busy"}]
    assert knock_id not in client._knock_send_error_handlers
