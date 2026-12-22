"""W0 observations of existing Hub, mailbox, and RPC wire producers.

These are structural baselines for surfaces that predate the telemetry facade.
They capture bytes or persisted JSON emitted by production implementations.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from kollabor_rpc.client import RpcClient
from plugins.hub.messenger import AgentMessenger
from plugins.hub.models import HubMessage
from plugins.hub.relay_client import RelayClient


class _Writer:
    def __init__(self) -> None:
        self.data = bytearray()

    def write(self, value: bytes) -> None:
        self.data.extend(value)

    async def drain(self) -> None:
        pass

    def close(self) -> None:
        pass


def _assert_no_otel_keys(value) -> None:
    """Reject telemetry-shaped keys recursively, regardless of nesting/case."""
    if isinstance(value, dict):
        for key, item in value.items():
            assert "otel" not in str(key).lower(), f"unexpected telemetry key: {key}"
            _assert_no_otel_keys(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_no_otel_keys(item)


@pytest.mark.asyncio
async def test_hub_socket_observes_production_json_line(monkeypatch) -> None:
    """Capture the exact line AgentMessenger writes to a Hub socket stream."""
    message = HubMessage(action="message", from_identity="wire-source", to="wire-target", content="probe")
    reader = asyncio.StreamReader()
    writer = _Writer()
    reader.feed_data(json.dumps({"type": "ack", "id": message.id}).encode() + b"\n")
    reader.feed_eof()

    async def open_stream(*args, **kwargs):
        return reader, writer

    monkeypatch.setattr(AgentMessenger, "_open", staticmethod(open_stream))
    assert await AgentMessenger.send_to_agent("/tmp/w0-socket", message)
    observed = bytes(writer.data).decode("utf-8")
    assert json.loads(observed) == message.to_dict()
    assert observed.endswith("\n")
    _assert_no_otel_keys(json.loads(observed))


@pytest.mark.asyncio
async def test_mailbox_observes_production_persisted_message(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("plugins.hub.messenger.get_messages_dir", lambda: tmp_path)
    message = HubMessage(action="message", from_identity="wire-source", to="wire-target", content="probe")

    assert await AgentMessenger.send_to_file("wire-target", message)
    records = list((tmp_path / "wire-target").glob("*.json"))
    assert len(records) == 1
    observed = json.loads(records[0].read_text(encoding="utf-8"))
    expected = message.to_dict()
    expected.pop("timestamp")
    observed_without_timestamp = dict(observed)
    observed_without_timestamp.pop("timestamp")
    assert observed_without_timestamp == expected
    assert isinstance(observed["timestamp"], (int, float))
    _assert_no_otel_keys(observed)


@pytest.mark.asyncio
async def test_rpc_client_observes_production_request_bytes() -> None:
    writer = _Writer()
    client = RpcClient(writer, default_timeout=1)
    call = asyncio.create_task(client.call("wire.probe", {"value": 7}, timeout=1))
    try:
        for _ in range(100):
            if writer.data:
                break
            await asyncio.sleep(0)
        frame, separator, remainder = bytes(writer.data).partition(b"\n")
        assert separator == b"\n" and not remainder
        observed = json.loads(frame)
        assert observed["action"] == "rpc_request"
        assert observed["method"] == "wire.probe"
        assert observed["params"] == {"value": 7}
        assert len(observed["request_id"]) == 32
        _assert_no_otel_keys(observed)
    finally:
        client.close()
        await asyncio.gather(call, return_exceptions=True)


@pytest.mark.asyncio
async def test_relay_captures_production_plaintext_before_encryption(monkeypatch) -> None:
    """Observe the real relay envelope at Box.encrypt's plaintext boundary."""
    from nacl.public import Box

    captured = []
    original_encrypt = Box.encrypt

    def capture_encrypt(box, plaintext, *args, **kwargs):
        captured.append(bytes(plaintext))
        return original_encrypt(box, plaintext, *args, **kwargs)

    monkeypatch.setattr(Box, "encrypt", capture_encrypt)
    client = RelayClient.__new__(RelayClient)
    from nacl.signing import SigningKey

    local = SigningKey.generate()
    remote = SigningKey.generate()
    peer = remote.verify_key.encode().hex()
    client.public_key = local.verify_key.encode().hex()
    client._store = SimpleNamespace(key=local)
    client._session_id = "local-session"
    client._peers = {peer: "peer-session"}
    client.state = SimpleNamespace(approvals={peer})
    client._state = "online"
    client._binding = lambda _peer: "room-binding"
    sent = []

    async def send_frame(frame, **kwargs):
        sent.append((frame, kwargs))

    client._send_frame = send_frame
    payload = {"nested": [{"value": 7}]}
    await client._send_encrypted(peer, "message", payload, "a" * 32)

    assert len(captured) == 1 and len(sent) == 1
    observed = json.loads(captured[0])
    assert observed["kind"] == "message"
    assert observed["payload"] == payload
    assert observed["room"] == "room-binding"
    assert sent[0][0]["type"] == "send"
    assert sent[0][0]["ciphertext"] != captured[0].decode()
    _assert_no_otel_keys(observed)


def test_recursive_no_otel_assertion_catches_injected_nested_mutation() -> None:
    wire = {"outer": [{"payload": {"OTelTraceId": "injected"}}]}
    with pytest.raises(AssertionError, match="OTelTraceId"):
        _assert_no_otel_keys(wire)

