"""Issue #2066: relay replies must not stall reads or leak knock tasks."""

import asyncio
import base64
import hashlib
import json
import secrets
import time

import pytest
import pytest_asyncio
from nacl.public import Box
from nacl.signing import VerifyKey

from plugins.hub import relay_client as transport
from plugins.hub.relay_client import RelayClient


class Wire:
    def __init__(self):
        self.clients = {}

    def add(self, client):
        self.clients[client.public_key] = client
        client._session_id = secrets.token_hex(16)
        client._state = "online"
        client._closed = False
        client.state.origin = "https://relay.example"

        class Socket:
            closed = False

            async def send_str(self, _raw):
                return None

        client._ws = Socket()


@pytest_asyncio.fixture
async def pair(tmp_path):
    wire = Wire()
    left = RelayClient(tmp_path / "left", state_dir=tmp_path / "state-left")
    right = RelayClient(tmp_path / "right", state_dir=tmp_path / "state-right")
    right.state.room = left.state.room
    for client in (left, right):
        wire.add(client)
    left.approve(right.public_key)
    right.approve(left.public_key)
    left._peers[right.public_key] = right._session_id
    right._peers[left.public_key] = left._session_id
    yield left, right, wire
    await left.close()
    await right.close()


def encrypted(sender, recipient, kind, payload):
    now = int(time.time())
    body = {
        "v": 1,
        "from": sender.public_key,
        "to": recipient.public_key,
        "from_session": sender._session_id,
        "to_session": recipient._session_id,
        "room": hashlib.sha256(bytes.fromhex(sender.state.room)).hexdigest(),
        "id": secrets.token_hex(16),
        "sent_at": now,
        "expires_at": now + 30,
        "kind": kind,
        "payload": payload,
    }
    box = Box(
        sender._store.key.to_curve25519_private_key(),
        VerifyKey(bytes.fromhex(recipient.public_key)).to_curve25519_public_key(),
    )
    return {
        "type": "message",
        "from": sender.public_key,
        "session": sender._session_id,
        "id": body["id"],
        "ciphertext": base64.b64encode(box.encrypt(json.dumps(body).encode())).decode(),
    }


@pytest.mark.asyncio
async def test_ping_reply_does_not_hold_reader_while_send_lock_is_busy(pair):
    left, right, _ = pair
    await left._send_lock.acquire()
    ping = asyncio.create_task(
        left._handle_frame(encrypted(right, left, "ping", {}))
    )
    try:
        await asyncio.sleep(0)
        await left._handle_frame({"type": "ack"})
        await asyncio.wait_for(asyncio.shield(ping), timeout=0.05)
    finally:
        left._send_lock.release()
    await ping


@pytest.mark.asyncio
async def test_pong_send_timeout_does_not_escape_frame_handler(pair, monkeypatch):
    left, right, _ = pair

    async def fail_send(*args, **kwargs):
        raise TimeoutError("slow websocket")

    monkeypatch.setattr(left, "_send_encrypted", fail_send)
    await left._handle_frame(encrypted(right, left, "ping", {}))
    await asyncio.sleep(0)
    assert left._state == "online"


@pytest.mark.asyncio
async def test_knock_dispatch_is_bounded_and_close_drains_tasks(pair):
    _, client, _ = pair
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def handle(_frame):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    client.set_knock_handler(handle)
    for index in range(100):
        client._dispatch_knock({"type": "knock", "id": str(index)})
    await started.wait()
    assert len(client._knock_tasks) <= transport.MAX_KNOCK_DISPATCH
    await client.close()
    assert cancelled.is_set()
    assert not client._knock_tasks


@pytest.mark.asyncio
async def test_connection_clear_cancels_knock_tasks(pair):
    _, client, _ = pair
    cancelled = asyncio.Event()

    async def handle(_frame):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    client.set_knock_handler(handle)
    client._dispatch_knock({"type": "knock", "id": "clear"})
    await asyncio.sleep(0)
    client._clear_connection()
    await asyncio.sleep(0)
    assert cancelled.is_set()
