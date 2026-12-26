"""The callback selection crosses the actual locally authenticated daemon socket."""

import asyncio
import json
import os
import sys
import tempfile

import pytest

CALLBACK = "https://callback.example/callback"


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="Unix peer credentials are not available on Windows")
async def test_existing_daemon_accepts_engine_callback_via_unix_peer(tmp_path):
    directory = tempfile.mkdtemp(prefix="k3467-rpc-", dir="/tmp")
    script = r'''
import asyncio, json, os, sys
from pathlib import Path
from types import SimpleNamespace
import plugins.hub.messenger as messenger
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_rpc import RpcServer
from kollabor_tui.display_tap import DisplayTap

async def main():
    messenger.get_socket_dir = lambda: Path(sys.argv[1])
    os.environ["KOLLAB_MCP_REMOTE_CALLBACK_URI"] = "https://stale.example/callback"
    integration = MCPIntegration.__new__(MCPIntegration)
    async def begin(name, callback):
        if name != "fixture" or callback != "https://callback.example/callback":
            raise ValueError("wrong callback")
        return {"status": "connected"}
    integration.begin_mcp_authorization = begin
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=integration)
    rpc = RpcServer()
    register_state_handlers(rpc, local)
    server = messenger.AgentSocketServer(agent_id="mcp-rpc-test", on_message=None, socket_name="mcp-rpc")
    server._display_tap = DisplayTap(history_size=10)
    server._rpc_server = rpc
    path = await server.start()
    print(json.dumps({"ready": str(path)}), flush=True)
    try:
        await asyncio.to_thread(sys.stdin.readline)
    finally:
        await server.stop()
asyncio.run(main())
'''
    env = os.environ.copy()
    env["KOLLAB_CONFIG_DIR"] = str(tmp_path / "config")
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", script, directory,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env,
    )
    assert process.stdin is not None and process.stdout is not None and process.stderr is not None
    writer = None
    try:
        ready = json.loads(await asyncio.wait_for(process.stdout.readline(), 30))
        reader, writer = await asyncio.open_unix_connection(ready["ready"])
        frames = [
            {"action": "attach", "mode": "interactive", "client_id": "engine"},
            {"action": "rpc_request", "request_id": "good", "method": "state.begin_remote_mcp_authorization",
             "params": {"name": "fixture", "callback_uri": CALLBACK}},
            {"action": "rpc_request", "request_id": "bad", "method": "state.begin_remote_mcp_authorization",
             "params": {"name": "fixture", "callback_uri": "https://user:secret@callback.example/callback"}},
        ]
        for frame in frames:
            writer.write((json.dumps(frame) + "\n").encode())
        await writer.drain()
        replies = {}
        while len(replies) < 2:
            message = json.loads(await asyncio.wait_for(reader.readline(), 30))
            if message.get("action") == "rpc_reply" and message.get("request_id") in {"good", "bad"}:
                replies[message["request_id"]] = message
        assert replies["good"]["result"] == {"status": "connected", "callback_uri": CALLBACK}
        assert replies["bad"]["result"]["error"]
        assert "secret" not in json.dumps(replies)
    finally:
        if writer is not None:
            writer.close()
            await writer.wait_closed()
        process.stdin.write(b"\n")
        await process.stdin.drain()
        process.stdin.close()
        result = await asyncio.wait_for(process.wait(), 30)
        stderr = await process.stderr.read()
        try:
            os.rmdir(directory)  # Only the empty directory created by this test.
        except OSError:
            pass
        assert result == 0, stderr.decode(errors="replace")
