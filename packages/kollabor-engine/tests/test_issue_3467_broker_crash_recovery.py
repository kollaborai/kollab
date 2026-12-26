"""A replacement engine cleans an agent start interrupted before its reply."""

import asyncio
import datetime
import hashlib
import json
import os
import socket
import sys
import tempfile
from pathlib import Path

import pytest
import pytest_asyncio
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.x509.oid import NameOID
from kollabor_engine.mcp_callback_mailbox import create_callback_app
from kollabor_engine.mcp_callback_mailbox_client import CallbackMailboxClient, CallbackMailboxError
from kollabor_engine.mcp_recovery_journal import MCPRecoveryJournal

IMAGE = "b" * 12
STATE = "S" * 43


@pytest_asyncio.fixture
async def callback_target(monkeypatch, tmp_path):
    key = ed25519.Ed25519PrivateKey.generate()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, algorithm=None)
    )
    cert_path, key_path = tmp_path / "callback-cert.pem", tmp_path / "callback-key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    key_path.chmod(0o600)
    monkeypatch.setenv("SSL_CERT_FILE", str(cert_path))
    monkeypatch.setattr("urllib.request.getproxies", lambda: {})
    ready = asyncio.Event()

    class CallbackServer(uvicorn.Server):
        async def startup(self, sockets=None):
            try:
                await super().startup(sockets=sockets)
            finally:
                ready.set()

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]

        async def local_only(host, target_port, *_args, **_kwargs):
            if host not in ("localhost", b"localhost") or int(target_port) != port:
                raise AssertionError("The fixture attempted a non-local network request")
            return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", port))]

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", local_only)
        server = CallbackServer(uvicorn.Config(
            create_callback_app("T" * 43), host="127.0.0.1", port=port, ssl_certfile=str(cert_path),
            ssl_keyfile=str(key_path), access_log=False, proxy_headers=False, log_level="warning", log_config=None,
        ))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            await ready.wait()
            if task.done():
                await task
            yield {"uri": f"https://localhost:{port}/callback", "transport": None}
        finally:
            server.should_exit = True
            await task


AGENT = r'''
import asyncio, json, sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode
import plugins.hub.messenger as messenger
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
import kollabor_agent.mcp_integration as integration_module
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_rpc import RpcServer
from kollabor_tui.display_tap import DisplayTap

async def main():
    messenger.get_socket_dir = lambda: Path(sys.argv[1])
    integration_module.get_config_directory = lambda: Path(sys.argv[3])
    integration = MCPIntegration(workspace=Path(sys.argv[1]))
    integration.mcp_servers["server"] = {"type": "http", "url": "https://example.invalid/mcp"}
    async def begin(_name, _callback, *, _attempt_id, _endpoint_identity, _recovery_scope):
        print(json.dumps({"started": _attempt_id}), flush=True)
        if len(sys.argv) > 2 and sys.argv[2] == "challenge":
            return {"status": "authorization_required", "attempt_id": _attempt_id, "callback_uri": _callback,
                    "authorization_url": "https://issuer.example/authorize?" + urlencode(
                        {"redirect_uri": _callback, "state": "S" * 43})}
        if len(sys.argv) > 2 and sys.argv[2] == "probe":
            return {"status": "connected", "attempt_id": _attempt_id, "callback_uri": _callback}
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
        if mode == "probe":
            owner = SessionReadContext(owner_id="local", phone_id="fixture")
            try:
                result = await broker.start("session-one", "server", owner)
            except ValueError:
                result = {"status": "rejected"}
            print(json.dumps({"result": result, "records": journal.snapshot()}), flush=True)
        else:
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
@pytest.mark.parametrize("same_scope", [True, False])
async def test_separate_engine_must_use_the_agents_recovery_directory(tmp_path, same_scope):
    socket_directory = Path(tempfile.mkdtemp(prefix="k3467-scope-", dir="/tmp"))
    agent_root, other_root = tmp_path / "agent", tmp_path / "other"
    for root in (agent_root, other_root):
        (root / "engine").mkdir(parents=True, mode=0o700)
    agent_journal = agent_root / "engine" / "mcp-authorization"
    with MCPRecoveryJournal(agent_journal):
        pass
    agent = await spawn(AGENT, socket_directory, "probe", agent_root)
    engine = None
    try:
        socket_path = (await read_json(agent))["socket"]
        journal = agent_journal if same_scope else other_root / "engine" / "mcp-authorization"
        engine = await spawn(ENGINE, "probe", socket_path, journal, agent.pid)
        result = await read_json(engine)
        assert result == {"result": {"status": "connected" if same_scope else "rejected"}, "records": []}
        assert await asyncio.wait_for(engine.wait(), 30) == 0
    finally:
        if engine is not None and engine.returncode is None:
            await finish(engine)
        await finish(agent)
        socket_directory.rmdir()


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="The fixture uses Unix peer credentials and a POSIX journal")
async def test_replacement_engine_cleans_start_that_never_returned(tmp_path):
    socket_directory = Path(tempfile.mkdtemp(prefix="k3467-crash-", dir="/tmp"))
    journal_path = tmp_path / "config" / "engine" / "mcp-authorization"
    journal_path.parent.mkdir(parents=True, mode=0o700)
    agent = await spawn(AGENT, socket_directory, "plain", tmp_path / "config")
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
@pytest.mark.parametrize("phase", ["before-arm", "after-arm"])
async def test_engine_crash_around_arm_recovers_agent_and_tls_mailbox(tmp_path, monkeypatch, callback_target, phase):
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1,::1")
    callback = callback_target["uri"]
    socket_directory = Path(tempfile.mkdtemp(prefix="k3467-arm-", dir="/tmp"))
    journal_path = tmp_path / "config" / "engine" / "mcp-authorization"
    journal_path.parent.mkdir(parents=True, mode=0o700)
    agent = await spawn(AGENT, socket_directory, "challenge", tmp_path / "config")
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
