"""Single-process scripted session used by the W0 paired integration test.

The session runs two real Hub senders through a temporary Unix socket and
mailbox, makes a fake-provider HTTP request, emits an RPC request, and captures
the relay plaintext immediately before encryption. No external service is used.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import openai
from nacl.public import Box
from nacl.signing import SigningKey

from kollabor_agent.mcp_integration import MCPServerConnection
from kollabor_agent.shell_executor import ShellExecutor
from kollabor_ai.providers.models import OpenAIConfig
from kollabor_ai.providers.openai_provider import OpenAIProvider
from kollabor_rpc.client import RpcClient
from plugins.hub.messenger import AgentMessenger
from plugins.hub.models import HubMessage
from plugins.hub.relay_client import RelayClient
from plugins.hub.relay_conversations import validate_message


class Writer:
    def __init__(self):
        self.data = bytearray()

    def write(self, value):
        self.data.extend(value)

    async def drain(self):
        pass

    def close(self):
        pass


def normalize(value, *, envelope=False):
    if isinstance(value, dict):
        random_fields = (
            {
                "id",
                "thread_id",
                "timestamp",
                "sent_at",
                "expires_at",
                "nonce",
                "request_id",
                "session_id",
                "from_session",
                "to_session",
            }
            if envelope
            else set()
        )
        return {key: "<normalized>" if key in random_fields else normalize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [normalize(item) for item in value]
    return value


async def main():
    observations = {
        "socket": [],
        "provider": [],
        "rpc": None,
        "relay": [],
        "mcp_tools": [],
        "mcp_result": None,
        "child": None,
    }
    with tempfile.TemporaryDirectory(prefix="kollab-w0-session-") as directory:
        root = Path(directory)
        import plugins.hub.messenger as messenger_module

        messenger_module.get_messages_dir = lambda: root / "mailbox"
        socket_path = root / "agents.sock"

        async def receive(reader, writer):
            line = await reader.readline()
            frame = json.loads(line)
            observations["socket"].append(frame)
            ack = {"type": "ack"}
            if "id" in frame:
                ack["id"] = frame["id"]
            writer.write(json.dumps(ack).encode() + b"\n")
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        try:
            server = await asyncio.start_unix_server(receive, path=str(socket_path))
        except PermissionError as exc:
            print("__W0_OBSERVATION__" + json.dumps({"socket_bind_blocked": str(exc)}))
            return
        try:
            for sender, recipient in (("agent-alpha", "agent-beta"), ("agent-beta", "agent-alpha")):
                msg = HubMessage(
                    action="message", from_identity=sender, to=recipient, content=f"{sender} scripted turn"
                )
                assert await AgentMessenger.send_to_agent(str(socket_path), msg)
                assert await AgentMessenger.send_to_file(recipient, msg)
            assert await AgentMessenger.send_turn_end(
                str(socket_path),
                thread_id="e" * 32,
                reply_to="f" * 32,
                replies=1,
                failed=False,
                outcome="end_turn",
                text="synthetic done",
                from_identity="agent-alpha",
            )
            await asyncio.sleep(0)
        finally:
            server.close()
            await server.wait_closed()

        mailbox = [json.loads(path.read_text()) for path in sorted(root.glob("**/*.json"))]

        mcp_fixture = Path(__file__).with_name("_telemetry_default_off_mcp_fixture.py")
        mcp = MCPServerConnection(
            "w0-synthetic",
            f"{sys.executable} {mcp_fixture}",
            request_timeout=5,
            startup_timeout=5,
        )
        assert await mcp.connect()
        try:
            assert await mcp.initialize()
            observations["mcp_tools"] = await mcp.list_tools()
            observations["mcp_result"] = await mcp.call_tool(
                "synthetic_echo", {"nested": {"label": "mcp-child-payload", "count": 7}}
            )
        finally:
            await mcp.close()

        os.environ["W0_CHILD_VALUE"] = "synthetic-child-value"
        child = await ShellExecutor().run_argv(
            [
                sys.executable,
                "-c",
                (
                    "import json, os; print(json.dumps({k: os.environ.get(k) for k in ("
                    "'TRACEPARENT', 'TRACESTATE', 'BAGGAGE', 'OTEL_EXPORTER_OTLP_ENDPOINT', "
                    "'OTEL_EXPORTER_OTLP_HEADERS', 'OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT', "
                    "'W0_CHILD_VALUE')}))"
                ),
            ],
            cwd=root,
            timeout=5,
        )
        observations["child"] = {
            "success": child.success,
            "exit_code": child.exit_code,
            "stdout": json.loads(child.stdout),
            "stderr": child.stderr,
        }

        def provider_capture(request):
            observations["provider"].append(
                {
                    "method": request.method,
                    "path": request.url.path,
                    "headers": {
                        key.lower(): value
                        for key, value in request.headers.items()
                        if key.lower() in {"traceparent", "tracestate", "baggage"}
                    },
                    "body": json.loads(request.content),
                }
            )
            return httpx.Response(
                200,
                json={
                    "id": "fixture",
                    "object": "chat.completion",
                    "created": 1,
                    "model": "fixture-model",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "fixture reply"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
                },
            )

        original_client = openai.AsyncOpenAI

        def client_factory(**kwargs):
            kwargs["http_client"] = httpx.AsyncClient(transport=httpx.MockTransport(provider_capture))
            return original_client(**kwargs)

        openai.AsyncOpenAI = client_factory
        provider = OpenAIProvider(
            OpenAIConfig(api_key="synthetic", model="fixture-model", base_url="https://fixture.invalid/v1")
        )
        await provider.initialize()
        try:
            response = await provider.call([{"role": "user", "content": "agent-alpha asks agent-beta"}])
            assert response.content[0].text == "fixture reply"
        finally:
            await provider.shutdown()

        rpc_writer = Writer()
        rpc = RpcClient(rpc_writer, default_timeout=1)
        rpc_task = asyncio.create_task(rpc.call("session.complete", {"agent": "agent-beta", "ok": True}, timeout=1))
        for _ in range(100):
            if rpc_writer.data:
                break
            await asyncio.sleep(0)
        observations["rpc"] = json.loads(bytes(rpc_writer.data).partition(b"\n")[0])
        rpc.close()
        await asyncio.gather(rpc_task, return_exceptions=True)

        local, remote = SigningKey(bytes(range(32))), SigningKey(bytes(range(32, 64)))
        peer = remote.verify_key.encode().hex()
        relay = RelayClient.__new__(RelayClient)
        relay.public_key = local.verify_key.encode().hex()
        relay._store = SimpleNamespace(key=local)
        relay._curve_private_key = local.to_curve25519_private_key()
        relay._peer_boxes = {}
        relay._session_id = "session-alpha"
        relay._peers = {peer: "session-beta"}
        relay.state = SimpleNamespace(approvals={peer})
        relay._state = "online"
        relay._binding = lambda _peer: "fixture-room"

        async def send_frame(frame, **kwargs):
            pass

        relay._send_frame = send_frame
        encrypt = Box.encrypt

        def capture(box, plaintext, *args, **kwargs):
            observations["relay"].append(json.loads(bytes(plaintext)))
            return encrypt(box, plaintext, *args, **kwargs)

        Box.encrypt = capture
        try:
            workspace = "d" * 32
            local_key = local.verify_key.encode().hex()
            payload = {
                "id": "b" * 32,
                "thread_id": "c" * 32,
                "reply_to": "",
                "from": f"relay:{peer}:{workspace}:agent-alpha",
                "to": f"relay:{local_key}:{workspace}:agent-beta",
                "from_identity": "agent-alpha",
                "from_coordinator": False,
                "to_identity": "agent-beta",
                "to_coordinator": False,
                "content": "handoff",
                "kind": "message",
                "expires_at": int(time.time()) + 300,
            }
            await relay._send_encrypted(peer, "message", payload, "a" * 32)
            for envelope in observations["relay"]:
                validate_message(envelope["payload"], peer_key=peer, workspace_id=workspace, local_key=local_key)
                # Only the validated payload's real expiry varies across runs.
                envelope["payload"]["expires_at"] = "<normalized>"
        finally:
            Box.encrypt = encrypt

        result = {
            "socket": [normalize(item, envelope=True) for item in observations["socket"]],
            "mailbox": [normalize(item, envelope=True) for item in mailbox],
            "provider": normalize(observations["provider"]),
            "rpc": normalize(observations["rpc"], envelope=True),
            "relay": [normalize(item, envelope=True) for item in observations["relay"]],
            "mcp_tools": observations["mcp_tools"],
            "mcp_result": observations["mcp_result"],
            "child": observations["child"],
        }
        print("__W0_OBSERVATION__" + json.dumps(result, sort_keys=True))


asyncio.run(main())
