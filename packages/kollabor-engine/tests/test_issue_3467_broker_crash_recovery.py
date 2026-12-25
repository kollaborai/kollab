"""A replacement engine cleans an agent start interrupted before its reply."""

import asyncio
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest
from kollabor_engine.mcp_callback_mailbox_client import CallbackMailboxClient, CallbackMailboxError
from kollabor_engine.mcp_recovery_journal import MCPRecoveryJournal

from tests.unit.test_issue_3467_mcp_phone_mailbox_e2e import callback_target as _callback_target

callback_target = _callback_target
IMAGE = "b" * 12
STATE = "S" * 43
AGENT = r'''
import asyncio, json, sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode
import plugins.hub.messenger as messenger
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_rpc import RpcServer
from kollabor_tui.display_tap import DisplayTap

async def main():
    messenger.get_socket_dir = lambda: Path(sys.argv[1])
    integration = MCPIntegration(workspace=Path(sys.argv[1]))
    integration.mcp_servers["server"] = {"type": "http", "url": "https://example.invalid/mcp"}
    async def begin(_name, _callback, *, _attempt_id, _endpoint_identity):
        print(json.dumps({"started": _attempt_id}), flush=True)
        if len(sys.argv) > 2 and sys.argv[2] == "challenge":
            return {"status": "authorization_required", "attempt_id": _attempt_id, "callback_uri": _callback,
                    "authorization_url": "https://issuer.example/authorize?" + urlencode(
                        {"redirect_uri": _callback, "state": "S" * 43})}
        await asyncio.Event().wait()
    integration.begin_remote_mcp_authorization = begin
    local = LocalStateService.__new__(LocalStateService)
    local._llm_service = SimpleNamespace(mcp_integration=integration)
    rpc = RpcServer()
    register_state_handlers(rpc, local, daemon_image="b" * 12)
    server = messenger.AgentSocketServer(agent_id="b" * 12, on_message=None, socket_name="agent")
    server._display_tap = DisplayTap(history_size=10)
    server._rpc_server = rpc
    path = await server.start()
    print(json.dumps({"socket": str(path)}), flush=True)
    try:
        await asyncio.to_thread(sys.stdin.readline)
    finally:
        await server.stop()
asyncio.run(main())
'''
ENGINE = r'''
import asyncio, json, os, sys
from pathlib import Path
from types import SimpleNamespace
import psutil
from kollabor_engine.daemon_pool import DaemonHandle
from kollabor_engine.mcp_callback_mailbox_client import CallbackMailboxClient
from kollabor_engine.mcp_recovery_journal import MCPRecoveryJournal
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.session_context import SessionReadContext

async def main():
    mode, socket_path, journal_path, pid_text, *extra = sys.argv[1:]
    callback = extra[0] if extra else "https://callback.example/callback"
    handle = DaemonHandle("session-one", "fixture", None)
    await handle.connect(socket_path)
    handle.pid = int(pid_text)
    handle.process_started_at = psutil.Process(handle.pid).create_time()
    session = SimpleNamespace(daemon=handle, state=handle.state, _mcp_lock=asyncio.Lock())
    journal = MCPRecoveryJournal(Path(journal_path))
    journal.__enter__()
    mailbox = CallbackMailboxClient(callback, "T" * 43) if extra else None
    broker = RemoteMCPAuthorizationBroker(callback, {"session-one": session}.get, journal=journal, mailbox=mailbox)
    if mode in ("before-arm", "after-arm"):
        original_arm = mailbox.arm
        async def held_arm(state, secret):
            if mode == "after-arm":
                await original_arm(state, secret)
            print(json.dumps({"arm": mode}), flush=True)
            await asyncio.Event().wait()
        mailbox.arm = held_arm
    if mode in ("start", "before-arm", "after-arm"):
        owner = SessionReadContext(owner_id="local", phone_id="fixture")
        asyncio.create_task(broker.start("session-one", "server", owner))
        print(json.dumps({"ready": True}), flush=True)
        await asyncio.to_thread(sys.stdin.readline)
        os._exit(0)
    try:
        result = await broker.recover_pending()
        print(json.dumps({"recovery": result, "records": journal.snapshot()}), flush=True)
    finally:
        await broker.close()
        if mailbox is not None:
            await mailbox.aclose()
        await handle.close(stop_process=False)
        journal.__exit__(None, None, None)
asyncio.run(main())
'''


async def spawn(script, *args):
    return await asyncio.create_subprocess_exec(
        sys.executable, "-c", script, *map(str, args), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )


async def read_json(process):
    assert process.stdout is not None
    return json.loads(await asyncio.wait_for(process.stdout.readline(), 30))


async def finish(process):
    if process.returncode is None:
        assert process.stdin is not None
        process.stdin.write(b"\n")
        await process.stdin.drain()
        process.stdin.close()
    assert await asyncio.wait_for(process.wait(), 30) == 0


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="The fixture uses Unix peer credentials and a POSIX journal")
async def test_replacement_engine_cleans_start_that_never_returned(tmp_path):
    socket_directory = Path(tempfile.mkdtemp(prefix="k3467-crash-", dir="/tmp"))
    journal_path = tmp_path / "journal"
    agent = await spawn(AGENT, socket_directory)
    first = second = None
    try:
        socket_path = (await read_json(agent))["socket"]
        first = await spawn(ENGINE, "start", socket_path, journal_path, agent.pid)
        assert (await read_json(first))["ready"] is True
        operation = (await read_json(agent))["started"]
        await finish(first)
        with MCPRecoveryJournal(journal_path) as journal:
            assert journal.snapshot()[0]["operation_id"] == operation
        second = await spawn(ENGINE, "recover", socket_path, journal_path, agent.pid)
        result = await read_json(second)
        assert result == {"recovery": {"recovered": 1, "pending": 0}, "records": []}
        assert await asyncio.wait_for(second.wait(), 30) == 0
    finally:
        if first is not None and first.returncode is None:
            await finish(first)
        if second is not None and second.returncode is None:
            await finish(second)
        await finish(agent)
        socket_directory.rmdir()


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="The fixture uses Unix peer credentials and a POSIX journal")
@pytest.mark.parametrize("callback_target", ["loopback-tls"], indirect=True)
@pytest.mark.parametrize("phase", ["before-arm", "after-arm"])
async def test_engine_crash_around_arm_recovers_agent_and_tls_mailbox(tmp_path, monkeypatch, callback_target, phase):
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1,::1")
    callback = callback_target["uri"]
    socket_directory = Path(tempfile.mkdtemp(prefix="k3467-arm-", dir="/tmp"))
    journal_path = tmp_path / "journal"
    agent = await spawn(AGENT, socket_directory, "challenge")
    first = second = None
    try:
        socket_path = (await read_json(agent))["socket"]
        first = await spawn(ENGINE, phase, socket_path, journal_path, agent.pid, callback)
        assert (await read_json(first))["ready"] is True
        operation = (await read_json(agent))["started"]
        assert (await read_json(first))["arm"] == phase
        await finish(first)
        with MCPRecoveryJournal(journal_path) as journal:
            record = journal.snapshot()[0]
            assert record["operation_id"] == operation
            assert record["state_digest"] == hashlib.sha256(STATE.encode()).hexdigest()
            assert not record["mailbox_settled"] and not record["daemon_settled"]
        content = (journal_path / "journal.json").read_text()
        assert STATE not in content and "T" * 43 not in content and "R" * 43 not in content
        second = await spawn(ENGINE, "recover-mailbox", socket_path, journal_path, agent.pid, callback)
        result = await read_json(second)
        assert result == {"recovery": {"recovered": 1, "pending": 0}, "records": []}
        assert await asyncio.wait_for(second.wait(), 30) == 0
        async with CallbackMailboxClient(callback, "T" * 43, transport=callback_target["transport"]) as mailbox:
            with pytest.raises(CallbackMailboxError):
                await mailbox.arm(STATE, "R" * 43)
    finally:
        if first is not None and first.returncode is None:
            await finish(first)
        if second is not None and second.returncode is None:
            await finish(second)
        await finish(agent)
        socket_directory.rmdir()
