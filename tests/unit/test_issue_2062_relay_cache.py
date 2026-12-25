"""Relay encryption reuses key agreement without reusing message nonces."""

import base64
import json
import secrets
import time
from unittest.mock import patch

import pytest
from nacl.public import Box as NaClBox
from nacl.signing import VerifyKey

from plugins.hub import relay_client
from plugins.hub.relay_client import RelayClient


@pytest.mark.asyncio
async def test_receive_reuses_box_for_repeated_peer_frames(tmp_path):
    receiver = RelayClient(tmp_path / "receiver", state_dir=tmp_path / "receiver-state")
    sender = RelayClient(tmp_path / "sender", state_dir=tmp_path / "sender-state")
    receiver.state.room = sender.state.room
    receiver.approve(sender.public_key)
    receiver._session_id = "receiver-session"
    receiver._peers[sender.public_key] = "sender-session"
    sender_box = NaClBox(
        sender._store.key.to_curve25519_private_key(),
        VerifyKey(bytes.fromhex(receiver.public_key)).to_curve25519_public_key(),
    )
    frames = []
    for _ in range(2):
        message_id = secrets.token_hex(16)
        now = int(time.time())
        body = {
            "v": 1,
            "from": sender.public_key,
            "to": receiver.public_key,
            "from_session": "sender-session",
            "to_session": "receiver-session",
            "room": receiver._binding(sender.public_key),
            "id": message_id,
            "sent_at": now,
            "expires_at": now + 30,
            "kind": "pong",
            "payload": {
                "reply_to": secrets.token_hex(16),
                "label": "sender",
                "workspace_id": sender.state.workspace_id,
            },
        }
        frames.append(
            {
                "type": "message",
                "from": sender.public_key,
                "session": "sender-session",
                "id": message_id,
                "ciphertext": base64.b64encode(
                    sender_box.encrypt(json.dumps(body).encode())
                ).decode(),
            }
        )

    with patch.object(relay_client, "Box", wraps=relay_client.Box) as box:
        for frame in frames:
            await receiver._receive_encrypted(frame)
        assert box.call_count == 1


@pytest.mark.asyncio
async def test_ping_reuses_box_and_revoke_discards_it(tmp_path):
    left = RelayClient(tmp_path / "left", state_dir=tmp_path / "left-state")
    right = RelayClient(tmp_path / "right", state_dir=tmp_path / "right-state")
    left.approve(right.public_key)
    left._state = "online"
    left._peers[right.public_key] = "peer-session"
    frames = []

    async def send(frame, **kwargs):
        frames.append(frame)
        left._pending[frame["id"]][1].set_result({})

    left._send_frame = send
    with patch.object(relay_client, "Box", wraps=relay_client.Box) as box:
        await left.ping(right.public_key)
        await left.ping(right.public_key)
        assert box.call_count == 1
        assert base64.b64decode(frames[0]["ciphertext"])[:24] != base64.b64decode(
            frames[1]["ciphertext"]
        )[:24]
        left.revoke(right.public_key)
        left.approve(right.public_key)
        await left.ping(right.public_key)
        assert box.call_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["rotate", "leave"])
async def test_room_lifecycle_discards_cached_box(tmp_path, action):
    left = RelayClient(tmp_path / "left", state_dir=tmp_path / "left-state")
    right = RelayClient(tmp_path / "right", state_dir=tmp_path / "right-state")
    left.approve(right.public_key)
    left._state = "online"
    left._peers[right.public_key] = "peer-session"

    async def send(frame, **kwargs):
        left._pending[frame["id"]][1].set_result({})

    left._send_frame = send
    with patch.object(relay_client, "Box", wraps=relay_client.Box) as box:
        await left.ping(right.public_key)
        if action == "leave":
            await left.leave()
        else:
            left.rotate_room()
        left.approve(right.public_key)
        left._state = "online"
        left._peers[right.public_key] = "peer-session"
        await left.ping(right.public_key)
        assert box.call_count == 2


def test_application_payload_parses_only_once():
    with patch.object(relay_client, "strict_json", wraps=relay_client.strict_json) as parse:
        assert RelayClient._application_payload({"text": "hello"}) == {"text": "hello"}
        assert parse.call_count == 1
