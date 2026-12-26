"""An agent image replacement cannot acknowledge its predecessor's recovery."""

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest
from kollabor_engine.daemon_pool import DaemonHandle
from kollabor_engine.mcp_recovery_journal import MCPRecoveryJournal
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.session_context import SessionReadContext

OLD_IMAGE = "a" * 12
NEW_IMAGE = "b" * 12
OPERATION = "c" * 32
CALLBACK = "https://callback.example/callback"

AGENT = r'''
import asyncio, json, os, sys
from pathlib import Path
from types import SimpleNamespace
import plugins.hub.messenger as messenger
import kollabor_agent.mcp_integration as integration_module
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_rpc import RpcServer
from kollabor_tui.display_tap import DisplayTap

async def main():
    directory, config, image, source = sys.argv[1:]
    messenger.get_socket_dir = lambda: Path(directory)
    integration_module.get_config_directory = lambda: Path(config)
    integration = MCPIntegration(workspace=Path(directory))
    integration.mcp_servers["server"] = {"type": "http", "url": "https://example.invalid/mcp"}
    async def begin(_name, callback, *, _attempt_id, _endpoint_identity, _recovery_scope):
        return {"status": "connected", "attempt_id": _attempt_id, "callback_uri": callback}
    integration.begin_remote_mcp_authorization = begin
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=integration)
    rpc = RpcServer()
    register_state_handlers(rpc, local, daemon_image=image)
    server = messenger.AgentSocketServer(agent_id=image, on_message=None, socket_name="agent")
    server._display_tap = DisplayTap(history_size=10)
    server._rpc_server = rpc
    path = await server.start()
    print(json.dumps({"path": str(path), "image": image, "pid": os.getpid()}), flush=True)
    command = await asyncio.to_thread(sys.stdin.readline)
    if image == "a" * 12 and command.strip() == "replace":
        os.execv(sys.executable, [sys.executable, "-c", source, directory, config, "b" * 12, source])
    await server.stop()

asyncio.run(main())
'''


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="This fixture uses Unix peer credentials and a POSIX journal")
async def test_same_pid_replacement_cannot_clear_old_image_record(tmp_path):
    config = tmp_path / "config"
    (config / "engine").mkdir(parents=True, mode=0o700)
    socket_dir = Path(tempfile.mkdtemp(prefix="k3467-exec-", dir="/tmp"))
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-c", AGENT, str(socket_dir), str(config), OLD_IMAGE, AGENT,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    old_handle = new_handle = None
    try:
        assert process.stdout is not None and process.stdin is not None
        old = json.loads(await asyncio.wait_for(process.stdout.readline(), 30))
        assert old["image"] == OLD_IMAGE and old["pid"] == process.pid
        started = psutil.Process(process.pid).create_time()
        old_handle = DaemonHandle("session", "fixture", None)
        await old_handle.connect(old["path"])
        assert old_handle._daemon_image == OLD_IMAGE
        journal_path = config / "engine" / "mcp-authorization"
        with MCPRecoveryJournal(journal_path) as journal:
            endpoint = await old_handle.state.fenced_mcp_server_identity("server")
            journal.reserve(OPERATION, "session", endpoint, OLD_IMAGE, process.pid, started, "d" * 64)
            await old_handle.close(stop_process=False)
            old_handle = None
            process.stdin.write(b"replace\n")
            await process.stdin.drain()
            new = json.loads(await asyncio.wait_for(process.stdout.readline(), 30))
            assert new["pid"] == process.pid and new["image"] == NEW_IMAGE
            assert psutil.Process(process.pid).create_time() == started
            new_handle = DaemonHandle("session", "fixture", None)
            await new_handle.connect(new["path"])
            new_handle.pid = process.pid
            new_handle.process_started_at = started
            assert new_handle._daemon_image == NEW_IMAGE
            session = SimpleNamespace(daemon=new_handle, state=new_handle.state, _mcp_lock=asyncio.Lock())
            broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session": session}.get, journal=journal)
            try:
                assert await broker.recover_pending() == {"recovered": 0, "pending": 1}
                with pytest.raises(ValueError, match="cleanup"):
                    await broker.start("session", "server", SessionReadContext(owner_id="local", phone_id="fixture"))
                assert journal.snapshot()[0]["operation_id"] == OPERATION
            finally:
                await broker.close()
    finally:
        if old_handle is not None:
            await old_handle.close(stop_process=False)
        if new_handle is not None:
            await new_handle.close(stop_process=False)
        if process.returncode is None:
            assert process.stdin is not None
            process.stdin.write(b"stop\n")
            await process.stdin.drain()
            process.stdin.close()
        assert await asyncio.wait_for(process.wait(), 30) == 0
        socket_dir.rmdir()
