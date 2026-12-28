"""W0 observations of existing Hub, mailbox, and RPC wire producers.

These are structural baselines for surfaces that predate the telemetry facade.
They capture bytes or persisted JSON emitted by production implementations.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from kollabor_rpc.client import RpcClient
from plugins.hub.messenger import AgentMessenger
from plugins.hub.models import HubMessage
from plugins.hub.relay_client import RelayClient
from plugins.hub.relay_conversations import validate_message

from ._telemetry_default_off_helpers import run_paired_observation

_WIRE_OBSERVER = r"""import asyncio, json, tempfile, time
from pathlib import Path
from types import SimpleNamespace
from kollabor_rpc.client import RpcClient
from plugins.hub.messenger import AgentMessenger
from plugins.hub.models import HubMessage
from plugins.hub.relay_client import RelayClient
from plugins.hub.relay_conversations import validate_message
class Writer:
    def __init__(self): self.data = bytearray()
    def write(self, value): self.data.extend(value)
    async def drain(self): pass
    def close(self): pass
def normalize(value, path=()):
    if isinstance(value, dict):
        volatile = {"id", "thread_id", "timestamp", "sent_at", "expires_at", "nonce", "request_id",
                    "session_id", "from_session", "to_session"}
        return {
            k: "<normalized>" if len(path) <= 1 and k in volatile else normalize(v, path + (k,))
            for k, v in value.items()
        }
    if isinstance(value, list): return [normalize(v, path) for v in value]
    return value
async def main():
    message = HubMessage(action="message", from_identity="wire-source", to="wire-target", content="probe")
    reader=asyncio.StreamReader(); writer=Writer()
    reader.feed_data(json.dumps({"type":"ack","id":message.id}).encode()+b"\n"); reader.feed_eof()
    async def stream(*args, **kwargs): return reader, writer
    AgentMessenger._open = staticmethod(stream)
    assert await AgentMessenger.send_to_agent("/tmp/w0-socket", message)
    socket_line=json.loads(bytes(writer.data).decode())
    with tempfile.TemporaryDirectory() as directory:
        import plugins.hub.messenger as messenger
        messenger.get_messages_dir = lambda: Path(directory)
        assert await AgentMessenger.send_to_file("wire-target", message)
        mailbox=json.loads(next((Path(directory)/"wire-target").glob("*.json")).read_text())
    rpc_writer=Writer(); client=RpcClient(rpc_writer, default_timeout=1)
    task=asyncio.create_task(client.call("wire.probe", {"value":7}, timeout=1))
    while not rpc_writer.data: await asyncio.sleep(0)
    rpc=json.loads(bytes(rpc_writer.data).partition(b"\n")[0])
    client.close()
    await asyncio.gather(task, return_exceptions=True)
    from nacl.public import Box
    from nacl.signing import SigningKey
    plaintext=[]; original=Box.encrypt
    def capture(box, value, *args, **kwargs): plaintext.append(bytes(value)); return original(box,value,*args,**kwargs)
    Box.encrypt=capture
    local=SigningKey(bytes(range(32))); remote=SigningKey(bytes(range(32,64))); peer=remote.verify_key.encode().hex()
    relay=RelayClient.__new__(RelayClient)
    relay.public_key=local.verify_key.encode().hex()
    relay._store=SimpleNamespace(key=local)
    relay._curve_private_key=local.to_curve25519_private_key(); relay._peer_boxes={}
    relay._session_id="local-session"; relay._peers={peer:"peer-session"}; relay.state=SimpleNamespace(approvals={peer})
    relay._state="online"; relay._binding=lambda _:"room-binding"
    async def send_frame(*args, **kwargs): pass
    relay._send_frame=send_frame
    workspace="d"*32
    payload={"id":"b"*32,"thread_id":"c"*32,"reply_to":"","from":f"relay:{peer}:{workspace}:wire-source","to":f"relay:{local.verify_key.encode().hex()}:{workspace}:wire-target","from_identity":"wire-source","from_coordinator":False,"to_identity":"wire-target","to_coordinator":False,"content":"probe","kind":"message","expires_at":int(time.time())+300}
    await relay._send_encrypted(peer,"message",payload,"a"*32)
    relay_envelope=json.loads(plaintext[0])
    validate_message(relay_envelope["payload"],peer_key=peer,workspace_id=workspace,local_key=local.verify_key.encode().hex())
    print("__W0_OBSERVATION__"+json.dumps({"socket":normalize(socket_line),"mailbox":normalize(mailbox),"rpc":normalize(rpc),"relay":normalize(relay_envelope)},sort_keys=True))
asyncio.run(main())
"""


@pytest.mark.parametrize("ambient", [False, True], ids=["clean-env", "ambient-env"])
def test_wire_producers_match_stub_subprocess(tmp_path, ambient):
    normal, stub = run_paired_observation(tmp_path, _WIRE_OBSERVER, ambient=ambient)
    assert normal == stub
    for item in normal.values():
        _assert_no_otel_keys(item)
    assert normal["socket"]["content"] == "probe"
    assert normal["mailbox"]["content"] == "probe"
    assert normal["rpc"]["params"] == {"value": 7}
    assert normal["relay"]["payload"]["content"] == "probe"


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
    client._curve_private_key = local.to_curve25519_private_key()
    client._peer_boxes = {}
    client._session_id = "local-session"
    client._peers = {peer: "peer-session"}
    client.state = SimpleNamespace(approvals={peer})
    client._state = "online"
    client._binding = lambda _peer: "room-binding"
    sent = []

    async def send_frame(frame, **kwargs):
        sent.append((frame, kwargs))

    client._send_frame = send_frame
    payload = {
        "id": "b" * 32,
        "thread_id": "c" * 32,
        "reply_to": "",
        "from": f"relay:{peer}:{'d' * 32}:wire-source",
        "to": f"relay:{local.verify_key.encode().hex()}:{'d' * 32}:wire-target",
        "from_identity": "wire-source",
        "from_coordinator": False,
        "to_identity": "wire-target",
        "to_coordinator": False,
        "content": "probe",
        "kind": "message",
        "expires_at": int(time.time()) + 300,
    }
    await client._send_encrypted(peer, "message", payload, "a" * 32)

    assert len(captured) == 1 and len(sent) == 1
    observed = json.loads(captured[0])

    validated = validate_message(
        observed["payload"],
        peer_key=peer,
        workspace_id="d" * 32,
        local_key=local.verify_key.encode().hex(),
    )
    assert validated == observed["payload"]
    assert set(observed) == {
        "v",
        "from",
        "to",
        "from_session",
        "to_session",
        "room",
        "id",
        "sent_at",
        "expires_at",
        "kind",
        "payload",
    }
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
