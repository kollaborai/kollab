"""Production Hub control request serializers stay telemetry-free."""

from __future__ import annotations

import asyncio
import ast
import json
from pathlib import Path

import pytest

from plugins.hub.messenger import AgentMessenger


ROOT = Path(__file__).resolve().parents[2]
MESSENGER = ROOT / "plugins/hub/messenger.py"

# This is the complete action inventory in AgentSocketServer._handle_connection.
# The final three were added after the original review snapshot.
KNOWN_ACTIONS = {
    "message", "ping", "get_context", "roster_update", "get_output",
    "subscribe", "attach", "get_status", "cron_jobs", "schedules_save",
    "shutdown_generation_check", "shutdown", "network_status", "health_status",
    "connect_proxy", "network_send", "network_attach", "rpc_request",
    "peer_forward", "peer_secure", "acp_hub_call", "acp_hub_status", "turn_end",
}
NEW_CONTROL_PLANE_ACTIONS = {"cron_jobs", "schedules_save", "shutdown_generation_check"}
ACTION_CLASSIFICATION = {
    "message": "send_to_agent covered by existing telemetry wire test",
    "ping": "captured by this test",
    "get_context": "captured by this test",
    "roster_update": "HubMessage sender path not captured here",
    "get_output": "captured by this test",
    "subscribe": "captured by this test",
    "attach": "engine attach caller not captured here",
    "get_status": "captured by this test",
    "cron_jobs": "caller serializer not captured here",
    "schedules_save": "caller serializer not captured here",
    "shutdown_generation_check": "captured with shutdown by this test",
    "shutdown": "captured with generation check by this test",
    "network_status": "captured by this test",
    "health_status": "captured by this test",
    "connect_proxy": "captured by this test",
    "network_send": "captured by this test",
    "network_attach": "captured by this test",
    "rpc_request": "RpcClient producer covered by existing telemetry wire and paired session tests",
    "peer_forward": "PeerTransport producer not captured here",
    "peer_secure": "PeerTransport producer not captured here",
    "acp_hub_call": "ACP client producer not captured here",
    "acp_hub_status": "ACP client producer not captured here",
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
        if isinstance(node.ops[0], (ast.In, ast.NotIn)) and node.comparators and isinstance(node.comparators[0], (ast.Tuple, ast.List)):
            found.update(v.value for v in node.comparators[0].elts if isinstance(v, ast.Constant) and isinstance(v.value, str))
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
        assert not ({"otel", "otel_trust", "traceparent", "tracestate", "trace_id", "span_id", "telemetry", "baggage"} & frame.keys()), method


@pytest.mark.asyncio
async def test_shutdown_sender_serializes_both_frames_without_contacting_a_service(monkeypatch) -> None:
    writer = _Writer()
    reader = asyncio.StreamReader()
    reader.feed_data(
        b'{"type":"generation_ok","agent_id":"agent","pid":41,"started_at":9.5}\n'
        b'{"type":"ack"}\n'
    )
    reader.feed_eof()

    async def open_fake(*_args, **_kwargs):
        return reader, writer

    monkeypatch.setattr(AgentMessenger, "_open", staticmethod(open_fake))
    assert await AgentMessenger.signal_shutdown(
        "synthetic-socket", "test", expected_agent_id="agent", expected_pid=41,
        expected_started_at=9.5,
    )
    frames = [json.loads(line) for line in bytes(writer.data).splitlines()]
    assert [frame["action"] for frame in frames] == ["shutdown_generation_check", "shutdown"]
    assert frames[0]["expected_pid"] == 41
    assert frames[1]["reason"] == "test"
    assert all(not ({"otel", "otel_trust", "traceparent", "tracestate", "trace_id", "span_id", "telemetry", "baggage"} & frame.keys()) for frame in frames)

