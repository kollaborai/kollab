"""Cross-worker relay routes respect the public send size without killing workers."""

import asyncio
import json

import pytest

from plugins.hub import relay_backend
from plugins.hub.relay_backend import PeerRecord, RedisRelayBackend, RelayLimits
from plugins.hub.relay_service import PeerConnection, _handle_send


def _route(ciphertext: str) -> dict[str, str]:
    return {
        "type": "route",
        "route_id": "c" * 32,
        "reply_node": "d" * 32,
        "room_hash": "b" * 64,
        "connection_id": "e" * 32,
        "to": "f" * 64,
        "to_session": "1" * 32,
        "from": "2" * 64,
        "session": "3" * 32,
        "id": "4" * 32,
        "ciphertext": ciphertext,
        "kind": "message",
        "ticket": "",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [60 * 1024, 448 * 1024])
async def test_valid_send_ciphertext_fits_cross_worker_route(size):
    sender = RedisRelayBackend.__new__(RedisRelayBackend)
    sender.node_id = "a" * 32
    sender.limits = RelayLimits()
    sender._pending_routes = {}
    receiver = RedisRelayBackend.__new__(RedisRelayBackend)
    receiver._state = object()
    destination = PeerRecord("f" * 64, "1" * 32, "d" * 32, "e" * 32)
    route = {
        "room_hash": "b" * 64,
        "from": "2" * 64,
        "session": "3" * 32,
        "id": "4" * 32,
        "ciphertext": "A" * size,
    }

    async def publish_to_receiver(_node_id, payload):
        encoded = relay_backend._bounded_json(payload)
        assert len(encoded.encode("utf-8")) <= relay_backend.MAX_BACKPLANE_MESSAGE_BYTES
        assert receiver._parse_node_message(encoded) == ("route", payload)
        sender._handle_control_message(
            "ack", {"route_id": payload["route_id"], "ok": True}
        )
        return 1

    sender._publish_node = publish_to_receiver

    assert await sender.forward(destination, route)


@pytest.mark.asyncio
async def test_oversized_internal_route_is_nacked_without_worker_shutdown():
    backend = RedisRelayBackend.__new__(RedisRelayBackend)
    backend._state = object()
    backend._node_channel = "relay:node:test"
    backend._ack_queue = asyncio.Queue()
    backend._pubsub = _OneMessagePubSub(
        {
            "type": "message",
            "channel": backend._node_channel,
            "data": json.dumps(_route("A" * (448 * 1024 + 4))),
        }
    )

    await backend._listen()

    assert await backend._ack_queue.get() == {
        "type": "ack",
        "reply_node": "d" * 32,
        "route_id": "c" * 32,
        "ok": False,
    }


class _OneMessagePubSub:
    def __init__(self, message):
        self.message = message

    async def listen(self):
        yield self.message


@pytest.mark.asyncio
async def test_oversized_cross_worker_send_does_not_fail_relay_or_disconnect_siblings():
    route_error = getattr(
        relay_backend, "RelayRouteTooLargeError", relay_backend.RelayBackendError
    )
    sent = []

    class WebSocket:
        async def send_str(self, value):
            sent.append(json.loads(value))

    sender = PeerConnection(WebSocket(), "127.0.0.1")
    sender.room_hash = "b" * 64
    sender.key = "a" * 64
    sender.session = "1" * 32
    sibling = PeerConnection(WebSocket(), "127.0.0.2")

    class State:
        ready = True
        connections = {sender, sibling}
        metrics = {
            "relay_forward_attempts_total": 0,
            "relay_forward_errors_total": 0,
            "relay_forward_delivered_total": 0,
        }
        failed = False

        async def destination(self, *_args):
            return object()

        async def forward(self, *_args):
            raise route_error("internal route exceeds bound")

        async def backend_failed(self):
            self.ready = False
            self.failed = True

    state = State()
    await _handle_send(
        state,
        sender,
        {
            "type": "send",
            "to": "f" * 64,
            "id": "2" * 32,
            "ciphertext": "AAAA",
        },
    )

    assert sent == [{"type": "error", "code": "frame_too_large", "id": "2" * 32}]
    assert state.ready and not state.failed
    assert sibling in state.connections
