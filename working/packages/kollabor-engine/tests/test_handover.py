"""Persistence records survive engine-process death without storing secrets."""

from __future__ import annotations

import asyncio
import json
import os
import select
import signal
import stat
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest
from kollabor_engine import handover
from kollabor_engine.handover import HandoverManifestError, HandoverStore
from kollabor_engine.hub_bridge import HubBridge

_OWNER_READY_TIMEOUT_SECONDS = 60


def _sleeping_process() -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def _spawn_manifest_owner(
    config_dir: Path,
    workspace: Path,
    socket_path: Path,
    marker_path: Path,
    port: int,
    startup_delay: float = 0,
) -> tuple[subprocess.Popen, int]:
    """Run the real store API in a throwaway owner and socket-serving daemon."""
    agent_program = r"""
import asyncio
import json
import sys
from pathlib import Path

async def handle(reader, writer):
    try:
        attach = await reader.readline()
        if attach:
            writer.write(b'{"type":"attach_ack"}\n')
            await writer.drain()
            detach = await reader.readline()
            if detach and json.loads(detach).get("type") == "detach":
                Path(sys.argv[2]).touch()
    finally:
        writer.close()
        await writer.wait_closed()

async def main():
    server = await asyncio.start_unix_server(handle, path=sys.argv[1])
    print("READY", flush=True)
    async with server:
        await server.serve_forever()

asyncio.run(main())
"""
    owner_program = r"""
import json
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
signal.signal(signal.SIGINT, signal.SIG_DFL)
from kollabor_engine.handover import HandoverStore
from kollabor_engine.hub_bridge import HubBridge
HubBridge.get_agent_by_identity = lambda *args, **kwargs: None
port = int(sys.argv[1])
config_dir = Path(sys.argv[2])
workspace = Path(sys.argv[3])
socket_path = sys.argv[4]
agent_program = sys.argv[5]
marker_path = sys.argv[6]
store = HandoverStore(port, config_dir=config_dir)
store.acquire()
time.sleep(float(sys.argv[7]))
daemon = subprocess.Popen(
    [sys.executable, "-c", agent_program, socket_path, marker_path],
    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    text=True, start_new_session=True,
)
assert daemon.stdout is not None and daemon.stdout.readline().strip() == "READY"
session = SimpleNamespace(
    session_id="web-session-1", requested_identity="lapis", agent="default",
    workspace=str(workspace), created_at=datetime.now(timezone.utc),
    conversation_id="conversation-abc", display_name="Work agent",
    profile=SimpleNamespace(name="anthropic", provider="anthropic", model="claude-test"),
    daemon=SimpleNamespace(
        pid=daemon.pid, identity="lapis", agent_name="default",
        project=str(workspace), socket_path=socket_path,
    ),
)
store.register_session(session)
print(json.dumps({"daemon_pid": daemon.pid}), flush=True)
signal.pause()
"""
    owner = subprocess.Popen(
        [
            sys.executable,
            "-c",
            owner_program,
            str(port),
            str(config_dir),
            str(workspace),
            str(socket_path),
            agent_program,
            str(marker_path),
            str(startup_delay),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        start_new_session=True,
    )
    assert owner.stdout is not None
    ready = []
    for _ in range(_OWNER_READY_TIMEOUT_SECONDS):
        ready, _, _ = select.select([owner.stdout], [], [], 1)
        if ready or owner.poll() is not None:
            break
    if not ready:
        owner.kill()
        owner.wait(timeout=3)
        raise AssertionError("fake engine owner did not register the daemon")
    record = json.loads(owner.stdout.readline())
    owner.stdout.close()
    return owner, int(record["daemon_pid"])


def test_fake_owner_registration_wait_allows_slow_startup(tmp_path: Path) -> None:
    """Owner startup under load may take longer than the former 10s wait."""
    owner = None
    daemon_pid = 0
    socket_path = Path("/tmp") / f"k2870-{uuid.uuid4().hex[:8]}.sock"
    try:
        owner, daemon_pid = _spawn_manifest_owner(
            tmp_path / "config",
            tmp_path,
            socket_path,
            tmp_path / "detached.txt",
            7433,
            startup_delay=10.1,
        )
    finally:
        if owner is not None:
            _stop_process(owner)
        if daemon_pid:
            _stop_pid(daemon_pid)
        socket_path.unlink(missing_ok=True)



def _session(tmp_path: Path, process: subprocess.Popen, socket_path: Path):
    return SimpleNamespace(
        session_id="web-session-1",
        requested_identity="lapis",
        agent="default",
        workspace=str(tmp_path),
        created_at=datetime.now(timezone.utc),
        conversation_id="conversation-abc",
        display_name="Work agent",
        profile=SimpleNamespace(
            name="anthropic",
            provider="anthropic",
            model="claude-test",
            api_key="must-never-be-persisted",
            base_url="https://user:password@example.test?token=secret",
        ),
        daemon=SimpleNamespace(
            pid=process.pid,
            identity="lapis",
            agent_name="default",
            project=str(tmp_path),
            socket_path=str(socket_path),
        ),
    )


def _stop_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=3)


def _disable_presence_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(HubBridge, "get_agent_by_identity", lambda *args, **kwargs: None)


def _fail_fsync_on_call(monkeypatch: pytest.MonkeyPatch, call_number: int) -> None:
    original_fsync = os.fsync
    calls = 0

    def fail_once(fd: int) -> None:
        nonlocal calls
        calls += 1
        if calls == call_number:
            raise OSError("simulated fsync failure")
        original_fsync(fd)

    monkeypatch.setattr(handover.os, "fsync", fail_once)


def test_manifest_is_port_scoped_private_and_excludes_profile_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _disable_presence_lookup(monkeypatch)
    daemon = _sleeping_process()
    socket_path = tmp_path / "agent.sock"
    socket_path.touch()
    store = HandoverStore(7433, config_dir=tmp_path / "config")
    other_port = HandoverStore(7434, config_dir=tmp_path / "config")
    try:
        assert store.path != other_port.path
        assert store.acquire() == []
        store.register_session(_session(tmp_path, daemon, socket_path))
        assert store.prepare_handover() == 1

        payload = store.path.read_text(encoding="utf-8")
        saved = json.loads(payload)
        row = saved["sessions"][0]
        assert saved["port"] == 7433
        assert saved["owner"]["source"] == "webui"
        assert row["source"] == "webui"
        assert row["daemon_pid"] == daemon.pid
        assert row["identity"] == "lapis"
        assert row["conversation_id"] == "conversation-abc"
        assert row["profile"] == {
            "name": "anthropic",
            "provider": "anthropic",
            "model": "claude-test",
        }
        assert "must-never-be-persisted" not in payload
        assert "password" not in payload
        if os.name != "nt":
            assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
            assert stat.S_IMODE(store.path.parent.stat().st_mode) == 0o700
    finally:
        store.close()
        _stop_process(daemon)


def test_second_live_engine_cannot_claim_same_port_manifest(
    tmp_path: Path,
) -> None:
    first = HandoverStore(7433, config_dir=tmp_path)
    second = HandoverStore(7433, config_dir=tmp_path)
    first.acquire()
    try:
        with pytest.raises(HandoverManifestError, match="already owns"):
            second.acquire()
    finally:
        first.close()
        second.close()


def test_manifest_owner_registration_retries_after_readiness_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_select = select.select
    select_calls = 0

    def delayed_select(readers, writers, exceptional, timeout=None):
        nonlocal select_calls
        select_calls += 1
        if select_calls == 1:
            return [], [], []
        return real_select(readers, writers, exceptional, timeout)

    monkeypatch.setattr(select, "select", delayed_select)
    socket_path = Path("/tmp") / f"k2868-{os.getpid()}-{uuid.uuid4().hex[:8]}.sock"
    owner, daemon_pid = _spawn_manifest_owner(
        tmp_path / "config", tmp_path, socket_path, tmp_path / "marker.txt", 7433
    )
    try:
        assert daemon_pid > 0
        assert select_calls >= 2
    finally:
        if owner.poll() is None:
            owner.kill()
            owner.wait(timeout=3)
        _stop_pid(daemon_pid)
        socket_path.unlink(missing_ok=True)


@pytest.mark.parametrize(
    "shutdown_signal",
    [signal.SIGINT, signal.SIGTERM, signal.SIGKILL],
    ids=["ctrl-c-sigint", "sigterm", "sigkill"],
)
@pytest.mark.asyncio
async def test_same_daemon_survives_engine_signal_and_is_reowned(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    shutdown_signal: int,
) -> None:
    """A real child PID survives owner signals and is adopted by a new lifespan."""
    if os.name != "posix":
        pytest.skip("signal-based process ownership test requires POSIX")
    from kollabor_engine import server
    from kollabor_engine.daemon_pool import DaemonPool
    from kollabor_engine.session import EngineSession

    _disable_presence_lookup(monkeypatch)
    monkeypatch.setattr(HubBridge, "discover_sessions", lambda self: [])
    monkeypatch.setattr(server, "_sessions", {})
    pool = DaemonPool()
    monkeypatch.setattr("kollabor_engine.session.get_daemon_pool", lambda: pool)

    async def no_op(self):
        return None

    monkeypatch.setattr(EngineSession, "_read_agent_facts", no_op)
    monkeypatch.setattr(EngineSession, "_track_events", no_op)
    monkeypatch.setattr(EngineSession, "_schedule_refresh", lambda self: None)

    socket_path = Path("/tmp") / f"k281-{os.getpid()}-{uuid.uuid4().hex[:8]}.sock"
    marker_path = tmp_path / "daemon-detached.txt"

    owner = None
    daemon_pid = 0
    second = None
    previous_sigint_handler = None
    if shutdown_signal == signal.SIGINT:
        previous_sigint_handler = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        owner, daemon_pid = _spawn_manifest_owner(
            tmp_path / "config", tmp_path, socket_path, marker_path, 7433
        )
        owner_pid = owner.pid
        os.kill(owner_pid, shutdown_signal)
        owner.wait(timeout=30)
        manifest = json.loads(
            (tmp_path / "config" / "engine" / "webui-7433.json").read_text(
                encoding="utf-8"
            )
        )
        assert manifest["owner"]["shutdown"] is False

        # The operating system released the old engine's lock without a
        # graceful marker; the next engine can only reown after PID validation.
        second = HandoverStore(7433, config_dir=tmp_path / "config")
        app = SimpleNamespace(state=SimpleNamespace(handover_store=second))
        async with server._engine_lifespan(app):
            adopted = server._sessions["web-session-1"]
            assert adopted.webui_owned is True
            assert adopted.external is False
            assert adopted.daemon.pid == daemon_pid
            assert adopted.daemon.owned is True
            assert adopted.conversation_id == "conversation-abc"

            restored_sidebar_row = adopted.to_dict()
            assert restored_sidebar_row["session_id"] == "web-session-1"
            assert restored_sidebar_row["conversation_id"] == "conversation-abc"
            assert psutil.Process(daemon_pid).is_running()

        deadline = asyncio.get_running_loop().time() + 10
        while not marker_path.exists() and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.05)
        assert marker_path.exists()

        # Ordinary engine shutdown detached the reowned handle; the process is
        # still available for an explicit WebUI Delete or /quit.
        assert psutil.Process(daemon_pid).is_running()
    finally:
        if previous_sigint_handler is not None:
            signal.signal(signal.SIGINT, previous_sigint_handler)
        if owner is not None and owner.poll() is None:
            owner.kill()
            owner.wait(timeout=10)
        if second is not None:
            second.close()
        socket_path.unlink(missing_ok=True)
        if daemon_pid:
            _stop_pid(daemon_pid)


def test_manifest_rejects_mismatched_discovered_pid_and_purges_dead_daemon(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _disable_presence_lookup(monkeypatch)
    daemon = _sleeping_process()
    socket_path = tmp_path / "agent.sock"
    socket_path.touch()
    store = HandoverStore(7433, config_dir=tmp_path / "config")
    try:
        store.acquire()
        store.register_session(_session(tmp_path, daemon, socket_path))
        wrong = {
            "session_id": "web-session-1",
            "daemon_pid": daemon.pid + 1,
            "identity": "lapis",
            "workspace": str(tmp_path),
            "socket_path": str(socket_path),
        }
        assert store.reown_rows([wrong]) == []
        _stop_process(daemon)
        assert store.reown_rows([]) == []

        assert store.prune_dead_sessions() == 1
    finally:
        store.close()
        _stop_process(daemon)


def test_restart_repairs_identical_aliases_without_stopping_daemons(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _disable_presence_lookup(monkeypatch)
    daemon, other = _sleeping_process(), _sleeping_process()
    socket_path, other_socket = tmp_path / "agent.sock", tmp_path / "other.sock"
    socket_path.touch()
    other_socket.touch()
    first = HandoverStore(7433, config_dir=tmp_path / "config")
    second = None
    try:
        first.acquire()
        original = _session(tmp_path, daemon, socket_path)
        first.register_session(original)
        separate = _session(tmp_path, other, other_socket)
        separate.session_id = "other-session"
        first.register_session(separate)
        saved = first._data["sessions"][0]
        duplicate = {**saved, "session_id": "alias-session", "created_at": saved["created_at"] + 1}
        # Reproduce an old manifest with a later alias listed before its owner.
        first._data["sessions"].insert(0, duplicate)
        first._write()
        first.close()

        second = HandoverStore(7433, config_dir=tmp_path / "config")
        second.acquire()
        assert second.prune_dead_sessions() == 1
        assert {row["session_id"] for row in second.reown_rows([])} == {
            "web-session-1", "other-session"
        }
        assert {row["session_id"] for row in json.loads(second.path.read_text())["sessions"]} == {
            "web-session-1", "other-session"
        }
        assert daemon.poll() is None and other.poll() is None
    finally:
        first.close()
        if second is not None:
            second.close()
        _stop_process(daemon)
        _stop_process(other)


def test_conflicting_alias_is_preserved_but_not_reowned_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _disable_presence_lookup(monkeypatch)
    daemon = _sleeping_process()
    socket_path = tmp_path / "agent.sock"
    socket_path.touch()
    store = HandoverStore(7433, config_dir=tmp_path / "config")
    try:
        store.acquire()
        session = _session(tmp_path, daemon, socket_path)
        store.register_session(session)
        saved = store._data["sessions"][0]
        store._data["sessions"].append({
            **saved, "session_id": "alias-session", "conversation_id": "different-conversation",
            "created_at": saved["created_at"] + 1,
        })
        store._write()
        assert store.prune_dead_sessions() == 0
        assert [row["session_id"] for row in store.reown_rows([])] == ["web-session-1"]
        assert len(json.loads(store.path.read_text())["sessions"]) == 2
        assert daemon.poll() is None
    finally:
        store.close()
        _stop_process(daemon)


def test_graceful_lifespan_can_restart_in_same_process(tmp_path: Path) -> None:
    first = HandoverStore(7433, config_dir=tmp_path)
    first.acquire()
    first.close()

    second = HandoverStore(7433, config_dir=tmp_path)
    try:
        assert second.acquire() == []
    finally:
        second.close()


def test_corrupt_manifest_is_preserved_and_startup_fails_closed(tmp_path: Path) -> None:
    store = HandoverStore(7433, config_dir=tmp_path)
    store.path.parent.mkdir(mode=0o700, parents=True)
    original = "{not valid json"
    store.path.write_text(original, encoding="utf-8")

    with pytest.raises(HandoverManifestError, match="cannot read handover manifest"):
        store.acquire()

    assert store.path.read_text(encoding="utf-8") == original
    store.close()


def _stop_pid(pid: int) -> None:
    try:
        process = psutil.Process(pid)
        process.terminate()
        process.wait(timeout=3)
    except psutil.NoSuchProcess:
        return
    except psutil.TimeoutExpired:
        try:
            process.kill()
            process.wait(timeout=3)
        except psutil.NoSuchProcess:
            pass


def test_remove_session_write_failure_restores_in_memory_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = HandoverStore(7433, config_dir=tmp_path / "config")
    store.acquire()
    row = {"session_id": "web-session-retry", "daemon_pid": 4321}
    store._data["sessions"] = [row]

    def fail_write() -> None:
        raise OSError("simulated manifest fsync failure")

    monkeypatch.setattr(store, "_write", fail_write)
    try:
        with pytest.raises(OSError, match="fsync"):
            store.remove_session("web-session-retry")
        assert store._data["sessions"] == [row]
    finally:
        store.close()


def test_remove_session_directory_sync_failure_keeps_installed_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    store = HandoverStore(7433, config_dir=tmp_path / "config")
    store.acquire()
    row = {"session_id": "web-session-sync", "daemon_pid": 4321}
    store._data["sessions"] = [row]
    store._write()
    _fail_fsync_on_call(monkeypatch, 2)

    try:
        store.remove_session("web-session-sync")

        assert store._data["sessions"] == []
        assert json.loads(store.path.read_text(encoding="utf-8"))["sessions"] == []
        assert "durability is uncertain" in caplog.text

        store._write()
        assert json.loads(store.path.read_text(encoding="utf-8"))["sessions"] == []
    finally:
        store.close()


def test_remove_session_replace_failure_restores_memory_and_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = HandoverStore(7433, config_dir=tmp_path / "config")
    store.acquire()
    row = {"session_id": "web-session-replace", "daemon_pid": 4321}
    store._data["sessions"] = [row]
    store._write()

    def fail_replace(source: str, destination: Path) -> None:
        raise OSError("simulated manifest replace failure")

    monkeypatch.setattr(handover.os, "replace", fail_replace)
    try:
        with pytest.raises(OSError, match="replace failure"):
            store.remove_session("web-session-replace")

        assert store._data["sessions"] == [row]
        assert json.loads(store.path.read_text(encoding="utf-8"))["sessions"] == [row]
    finally:
        store.close()


def test_register_session_file_sync_failure_restores_memory_and_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _disable_presence_lookup(monkeypatch)
    daemon = _sleeping_process()
    socket_path = tmp_path / "agent.sock"
    socket_path.touch()
    store = HandoverStore(7433, config_dir=tmp_path / "config")
    store.acquire()
    _fail_fsync_on_call(monkeypatch, 1)

    try:
        with pytest.raises(OSError, match="fsync failure"):
            store.register_session(_session(tmp_path, daemon, socket_path))

        assert store._data["sessions"] == []
        assert json.loads(store.path.read_text(encoding="utf-8"))["sessions"] == []
    finally:
        store.close()
        _stop_process(daemon)


def test_register_session_directory_sync_failure_reowns_live_agent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _disable_presence_lookup(monkeypatch)
    daemon = _sleeping_process()
    socket_path = tmp_path / "agent.sock"
    socket_path.touch()
    first = HandoverStore(7433, config_dir=tmp_path / "config")
    second = None
    first.acquire()
    _fail_fsync_on_call(monkeypatch, 2)

    try:
        first.register_session(_session(tmp_path, daemon, socket_path))
        assert [row["session_id"] for row in first._data["sessions"]] == ["web-session-1"]
        assert [row["session_id"] for row in json.loads(first.path.read_text())["sessions"]] == [
            "web-session-1"
        ]
        assert "durability is uncertain" in caplog.text

        first.close()
        second = HandoverStore(7433, config_dir=tmp_path / "config")
        assert [row["session_id"] for row in second.acquire()] == ["web-session-1"]
        assert [row["session_id"] for row in second.reown_rows([])] == ["web-session-1"]
        assert daemon.poll() is None
    finally:
        first.close()
        if second is not None:
            second.close()
        _stop_process(daemon)


def test_prune_directory_sync_failure_does_not_restore_stopped_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _disable_presence_lookup(monkeypatch)
    daemon = _sleeping_process()
    socket_path = tmp_path / "agent.sock"
    socket_path.touch()
    first = HandoverStore(7433, config_dir=tmp_path / "config")
    second = None
    first.acquire()
    first.register_session(_session(tmp_path, daemon, socket_path))
    _stop_process(daemon)
    _fail_fsync_on_call(monkeypatch, 2)

    try:
        assert first.prune_dead_sessions() == 1
        assert first._data["sessions"] == []
        assert json.loads(first.path.read_text(encoding="utf-8"))["sessions"] == []

        first.close()
        second = HandoverStore(7433, config_dir=tmp_path / "config")
        assert second.acquire() == []
        assert second.reown_rows([]) == []
    finally:
        first.close()
        if second is not None:
            second.close()
        _stop_process(daemon)


def test_close_file_sync_failure_restores_in_memory_owner_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = HandoverStore(7433, config_dir=tmp_path / "config")
    store.acquire()
    before = json.loads(store.path.read_text(encoding="utf-8"))["owner"]
    _fail_fsync_on_call(monkeypatch, 1)

    store.close()

    after = json.loads(store.path.read_text(encoding="utf-8"))["owner"]
    assert store._data["owner"] == after == before


def test_close_directory_sync_failure_reports_uncertainty_and_allows_reownership(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    first = HandoverStore(7433, config_dir=tmp_path / "config")
    first.acquire()
    second = None
    _fail_fsync_on_call(monkeypatch, 2)

    try:
        first.close()
        assert json.loads(first.path.read_text(encoding="utf-8"))["owner"]["shutdown"] is True
        assert "durability is uncertain" in caplog.text

        second = HandoverStore(7433, config_dir=tmp_path / "config")
        assert second.acquire() == []
    finally:
        first.close()
        if second is not None:
            second.close()
