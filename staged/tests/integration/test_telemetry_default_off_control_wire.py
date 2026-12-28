"""Production Hub control request serializers stay telemetry-free."""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path

import pytest

from plugins.hub.messenger import AgentMessenger

ROOT = Path(__file__).resolve().parents[2]
MESSENGER = ROOT / "plugins/hub/messenger.py"

# This is the complete action inventory in AgentSocketServer._handle_connection.
# The final three were added after the original review snapshot.
KNOWN_ACTIONS = {
    "message",
    "context_ledger_update",
    "ping",
    "get_context",
    "roster_update",
    "get_output",
    "subscribe",
    "attach",
    "get_status",
    "cron_jobs",
    "schedules_save",
    "shutdown_generation_check",
    "shutdown",
    "network_status",
    "health_status",
    "connect_proxy",
    "network_send",
    "network_attach",
    "rpc_request",
    "peer_forward",
    "peer_secure",
    "acp_hub_call",
    "acp_hub_status",
    "turn_end",
}
NEW_CONTROL_PLANE_ACTIONS = {"cron_jobs", "schedules_save", "shutdown_generation_check"}
ACTION_CLASSIFICATION = {
    "message": "send_to_agent covered by existing telemetry wire test",
    "context_ledger_update": "broadcast through send_to_agent, the producer of message",
    "ping": "captured by this test",
    "get_context": "captured by this test",
    "roster_update": "receiver-only: dispatcher constructs HubMessage from inbound agents; no in-repo sender",
    "get_output": "captured by this test",
    "subscribe": "captured by this test",
    "attach": "AttachClient.run production frame captured below",
    "get_status": "captured by this test",
    "cron_jobs": "routes.hub list_cron_jobs through HubBridge.query_socket captured below",
    "schedules_save": "routes.hub _save_schedule_rows through HubBridge.query_socket captured below",
    "shutdown_generation_check": "captured with shutdown by this test",
    "shutdown": "captured with generation check by this test",
    "network_status": "captured by this test",
    "health_status": "captured by this test",
    "connect_proxy": "captured by this test",
    "network_send": "captured by this test",
    "network_attach": "captured by this test",
    "rpc_request": "RpcClient producer covered by existing telemetry wire and paired session tests",
    "peer_forward": "PeerTransport direct request captured below",
    "peer_secure": "PeerTransport direct request captured below",
    "acp_hub_call": "ACP socket producer captured below",
    "acp_hub_status": "ACP socket producer captured below",
    "turn_end": "send_turn_end producer covered by paired session tests",
}


def _dispatcher_actions() -> set[str]:
    tree = ast.parse(MESSENGER.read_text(encoding="utf-8"))
    server = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "AgentSocketServer")
    handler = next(n for n in server.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_handle_connection")
    found: set[str] = set()
    for node in ast.walk(handler):
        if not isinstance(node, ast.Compare) or not isinstance(node.left, ast.Name) or node.left.id != "action":
            continue
        values = list(node.comparators)
        if isinstance(node.left, (ast.Tuple, ast.List)):
            values.extend(node.left.elts)
        for value in values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                found.add(value.value)
        if (
            isinstance(node.ops[0], (ast.In, ast.NotIn))
            and node.comparators
            and isinstance(node.comparators[0], (ast.Tuple, ast.List))
        ):
            found.update(
                v.value for v in node.comparators[0].elts if isinstance(v, ast.Constant) and isinstance(v.value, str)
            )
    return found


def test_socket_server_action_inventory_is_explicit_and_complete() -> None:
    observed = _dispatcher_actions()
    assert observed == KNOWN_ACTIONS
    assert set(ACTION_CLASSIFICATION) == KNOWN_ACTIONS
    assert NEW_CONTROL_PLANE_ACTIONS <= KNOWN_ACTIONS


class _Writer:
    def __init__(self) -> None:
        self.data = bytearray()

    def write(self, value: bytes) -> None:
        self.data.extend(value)

    async def drain(self) -> None:
        pass

    def close(self) -> None:
        pass

    async def wait_closed(self) -> None:
        pass


@pytest.mark.asyncio
async def test_agent_messenger_control_requests_emit_real_production_frames(monkeypatch) -> None:
    cases = [
        ("ping_agent", ("sock",), {"type": "pong"}, "ping"),
        ("request_context", ("sock", 17), {"type": "context", "content": "x"}, "get_context"),
        ("request_output_diagnostic", ("sock", 13), {"type": "output", "lines": []}, "get_output"),
        ("request_status", ("sock",), {"type": "status"}, "get_status"),
        ("request_network_status", ("sock",), {"type": "network_status"}, "network_status"),
        ("request_health_status", ("sock",), {"type": "health_status"}, "health_status"),
        ("request_connect_proxy", ("sock", "inspect", {"probe": True}), {"result": {}}, "connect_proxy"),
        ("request_network_send", ("sock", "agent@device", "probe", 0), {"type": "network_sent"}, "network_send"),
        ("request_network_attach", ("sock", "agent@device"), {"type": "network_attach"}, "network_attach"),
        ("subscribe", ("sock",), {"type": "ack"}, "subscribe"),
    ]
    for method, args, response, action in cases:
        writer = _Writer()
        reader = asyncio.StreamReader()
        reader.feed_data(json.dumps(response).encode() + b"\n")
        reader.feed_eof()

        async def open_fake(*_args, **_kwargs):
            return reader, writer

        monkeypatch.setattr(AgentMessenger, "_open", staticmethod(open_fake))
        await getattr(AgentMessenger, method)(*args)
        lines = bytes(writer.data).splitlines()
        assert lines, method
        frame = json.loads(lines[0])
        assert frame["action"] == action, method
        assert not (
            {"otel", "otel_trust", "traceparent", "tracestate", "trace_id", "span_id", "telemetry", "baggage"}
            & frame.keys()
        ), method


@pytest.mark.asyncio
async def test_shutdown_sender_serializes_both_frames_without_contacting_a_service(monkeypatch) -> None:
    writer = _Writer()
    reader = asyncio.StreamReader()
    reader.feed_data(b'{"type":"generation_ok","agent_id":"agent","pid":41,"started_at":9.5}\n{"type":"ack"}\n')
    reader.feed_eof()

    async def open_fake(*_args, **_kwargs):
        return reader, writer

    monkeypatch.setattr(AgentMessenger, "_open", staticmethod(open_fake))
    assert await AgentMessenger.signal_shutdown(
        "synthetic-socket",
        "test",
        expected_agent_id="agent",
        expected_pid=41,
        expected_started_at=9.5,
    )
    frames = [json.loads(line) for line in bytes(writer.data).splitlines()]
    assert [frame["action"] for frame in frames] == ["shutdown_generation_check", "shutdown"]
    assert frames[0]["expected_pid"] == 41
    assert frames[1]["reason"] == "test"
    assert all(
        not (
            {"otel", "otel_trust", "traceparent", "tracestate", "trace_id", "span_id", "telemetry", "baggage"}
            & frame.keys()
        )
        for frame in frames
    )


def _assert_no_telemetry(value) -> None:
    forbidden = {"otel", "otel_trust", "traceparent", "tracestate", "trace_id", "span_id", "telemetry", "baggage"}
    if isinstance(value, dict):
        assert not forbidden.intersection(value)
        for child in value.values():
            _assert_no_telemetry(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _assert_no_telemetry(child)


@pytest.mark.asyncio
async def test_acp_socket_producers_emit_clean_production_frames(monkeypatch, tmp_path) -> None:
    from kollabor import mcp_hub

    token_file = tmp_path / "owner-local-token"
    token_file.write_text("synthetic-token\n", encoding="utf-8")
    monkeypatch.setenv("KOLLAB_ACP_HUB_SOCKET", "synthetic-local-socket")
    monkeypatch.setenv("KOLLAB_ACP_HUB_TOKEN_FILE", str(token_file))
    monkeypatch.setenv("KOLLAB_ACP_GENERATION", "generation-7")
    frames = []

    class Reader:
        def __init__(self, response):
            self.response = response

        async def readline(self):
            return json.dumps(self.response).encode() + b"\n"

    class Writer(_Writer):
        async def wait_closed(self):
            pass

    async def connect(path):
        assert path == "synthetic-local-socket"
        writer = Writer()
        frames.append(writer)
        response = (
            {"type": "acp_hub_status", "roster": []} if len(frames) == 1 else {"type": "acp_hub_call", "result": None}
        )
        return Reader(response), writer

    monkeypatch.setattr(mcp_hub.local_ipc, "connect", connect)
    await mcp_hub._binding_from_socket()
    await mcp_hub._call_socket("hub_status", {"timeout": 1})
    observed = [json.loads(bytes(writer.data).splitlines()[0]) for writer in frames]
    assert observed == [
        {"action": "acp_hub_status", "token": "synthetic-token", "generation": "generation-7"},
        {
            "action": "acp_hub_call",
            "name": "hub_status",
            "arguments": {"timeout": 1},
            "token": "synthetic-token",
            "generation": "generation-7",
        },
    ]
    for frame in observed:
        _assert_no_telemetry(frame)


@pytest.mark.asyncio
async def test_peer_transport_direct_producers_emit_clean_requests(monkeypatch) -> None:
    from plugins.hub.peer_transport import PeerMeshRuntime

    transport = object.__new__(PeerMeshRuntime)
    transport.direct_enabled = True
    transport.endpoint_identity_manager = object()
    transport._direct_sender = None
    captured = []

    async def direct_request(peer_key, request, result_type, *, timeout, before_send=None):
        captured.append((peer_key, request, result_type, timeout))
        return {"type": result_type, "response": {}}

    transport._direct_request = direct_request
    carrier = {"opaque": {"payload": "synthetic"}}
    secure_payload = {"record": "synthetic"}
    await transport._send_direct_peer_forward("peer-key", carrier, timeout=2)
    await transport._send_direct_secure("peer-key", "probe", secure_payload, timeout=3)
    assert captured == [
        ("peer-key", {"action": "peer_forward", "frame": carrier}, "peer_forward_result", 2),
        ("peer-key", {"action": "peer_secure", "method": "probe", "payload": secure_payload}, "peer_secure_result", 3),
    ]
    for _, request, _, _ in captured:
        _assert_no_telemetry(request)


@pytest.mark.asyncio
async def test_engine_schedule_routes_use_real_hub_bridge_serializer(monkeypatch, tmp_path) -> None:
    from kollabor_engine.routes import hub as hub_routes

    agent = {"agent_id": "synthetic-agent", "identity": "synthetic"}
    socket_path = tmp_path / "agent.sock"
    socket_path.touch()
    sent = []

    class Reader:
        async def readline(self):
            return b'{"type":"cron_jobs","jobs":[]}\n'

    class Writer:
        def write(self, frame):
            sent.append(json.loads(frame))

        async def drain(self):
            pass

        def close(self):
            pass

        async def wait_closed(self):
            pass

    # Exercise route fan-out and the real HubBridge query_socket serializer.
    from kollabor_engine.hub_bridge import HubBridge

    bridge = object.__new__(HubBridge)
    bridge.get_agents = lambda *, use_cache: [agent]
    bridge._fresh_agent = lambda agent_id: {**agent, "socket_path": str(socket_path)}
    monkeypatch.setattr(hub_routes, "_bridge", bridge)

    async def open_fake(path):
        assert path == str(socket_path)
        return Reader(), Writer()

    monkeypatch.setattr(asyncio, "open_unix_connection", open_fake)
    await hub_routes.list_cron_jobs(refresh=True, timeout=1)

    # The schedule save route uses the same production bridge serializer; supply its route deps.
    monkeypatch.setattr(hub_routes, "_schedules_dir", lambda: tmp_path)
    # Make the fake response match the operation being queried.
    original_reader = Reader.readline

    async def schedule_reader(self):
        return b'{"type":"schedules_save","ok":true,"via":"local"}\n'

    Reader.readline = schedule_reader
    try:
        await hub_routes._save_schedule_rows([])
    finally:
        Reader.readline = original_reader

    assert sent == [
        {"action": "cron_jobs"},
        {"action": "schedules_save", "rows": []},
    ]
    for frame in sent:
        _assert_no_telemetry(frame)


@pytest.mark.asyncio
async def test_attach_client_run_emits_production_readonly_frame(monkeypatch) -> None:
    from kollabor import attach_client

    writer = _Writer()
    reader = asyncio.StreamReader()
    reader.feed_data(b'{"type":"attach_ack","uptime":0}\n')
    reader.feed_eof()

    async def connect(path):
        assert path == "synthetic-socket"
        return reader, writer

    monkeypatch.setattr(attach_client.local_ipc, "connect", connect)
    monkeypatch.setattr("plugins.hub.messenger.require_own_socket", lambda _path: None)
    client = attach_client.AttachClient("synthetic-socket", "synthetic", interactive=False)
    await client.run()
    frames = [json.loads(line) for line in bytes(writer.data).splitlines()]
    assert frames[0]["action"] == "attach"
    assert frames[0]["mode"] == "readonly"
    assert frames[0]["client_id"].startswith("attach-")
    assert frames[1] == {"type": "detach"}
    _assert_no_telemetry(frames[0])


def test_roster_update_is_receiver_only_and_dispatcher_builds_real_message() -> None:
    # Source inventory confirms all constructions are in the inbound dispatcher;
    # no production sender exists to capture or represent as wire evidence.
    tree = ast.parse(MESSENGER.read_text(encoding="utf-8"))
    server = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "AgentSocketServer")
    handler = next(n for n in server.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_handle_connection")
    branches = [
        node
        for node in ast.walk(handler)
        if isinstance(node, ast.If)
        and isinstance(node.test, ast.Compare)
        and isinstance(node.test.left, ast.Name)
        and node.test.left.id == "action"
        and any(isinstance(c, ast.Constant) and c.value == "roster_update" for c in node.test.comparators)
    ]
    assert len(branches) == 1
    branch_source = ast.get_source_segment(MESSENGER.read_text(encoding="utf-8"), branches[0])
    assert 'content=json.dumps(msg_data.get("agents", []))' in branch_source
    assert 'from_identity="hub"' in branch_source
    assert "await self._on_message(" in branch_source
