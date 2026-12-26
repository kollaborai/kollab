"""Engine startup claims recovery storage before exposing remote sign-in."""

import asyncio
import hashlib
import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import psutil
import pytest
from kollabor_engine import server
from kollabor_engine.mcp_recovery_journal import MCPRecoveryJournal

PORT = 42971
IMAGE = "b" * 12
OPERATION = "a" * 32


@pytest.fixture
def isolated_engine(tmp_path, monkeypatch):
    config = tmp_path / "config"
    config.mkdir(mode=0o700)
    engine = config / "engine"
    engine.mkdir(mode=0o700)
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(config))
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_AUTH_EXPERIMENTAL", "1")
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", "https://callback.example/callback")
    monkeypatch.delenv("KOLLAB_MCP_REMOTE_MAILBOX_SECRET_REF", raising=False)
    monkeypatch.setattr(sys, "argv", ["pytest", "--no-plugins"])
    monkeypatch.setattr(server, "_sessions", {})
    monkeypatch.setattr("kollabor_ai.jobs.migrate_legacy_keys", lambda *_args: None)
    app = server.create_app(port=PORT)
    app.state.phone_link = None
    app.state.voice = None
    app.state.plugin_dispatcher = None
    app.state.plugin_jobs = None
    app.state.plugin_service_controls = None
    return app, engine


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="Windows journal ownership is not implemented")
async def test_startup_claims_journal_and_recovers_before_clearing_record(isolated_engine):
    app, engine = isolated_engine
    cleaned = asyncio.Event()

    async def abandon(_name, _operation):
        cleaned.set()

    state = SimpleNamespace(abandon_fenced_remote_mcp_authorization=AsyncMock(side_effect=abandon))
    daemon = SimpleNamespace(
        pid=os.getpid(), process_started_at=psutil.Process().create_time(), _daemon_image=IMAGE, state=state,
    )
    agent = SimpleNamespace(
        daemon=daemon, state=state, _mcp_lock=asyncio.Lock(), webui_owned=True, shutdown=AsyncMock(),
    )
    server._sessions["session-one"] = agent
    directory = engine / "mcp-authorization"
    with MCPRecoveryJournal(directory) as journal:
        server_identity = hashlib.sha256(b"kollab-mcp-server\0server").hexdigest()
        journal.reserve(
            OPERATION, "session-one", server_identity, IMAGE, daemon.pid, daemon.process_started_at, "d" * 64,
        )
    assert app.state.mcp_remote_authorization is None
    async with app.router.lifespan_context(app):
        broker = app.state.mcp_remote_authorization
        assert broker is not None and app.state.mcp_recovery_journal is not None
        await cleaned.wait()
        async with broker._recovery_lock:
            assert app.state.mcp_recovery_journal.snapshot() == []
        state.abandon_fenced_remote_mcp_authorization.assert_awaited_once_with(None, OPERATION)
    with MCPRecoveryJournal(directory) as journal:
        assert journal.snapshot() == []


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="Windows journal ownership is not implemented")
async def test_busy_journal_disables_remote_sign_in_without_overwriting_it(isolated_engine):
    app, engine = isolated_engine
    directory = engine / "mcp-authorization"
    with MCPRecoveryJournal(directory) as existing:
        existing.reserve(
            OPERATION, "session-one", "c" * 64, IMAGE, os.getpid(), psutil.Process().create_time(), "d" * 64,
        )
        async with app.router.lifespan_context(app):
            assert app.state.mcp_remote_authorization is None
            assert existing.snapshot()[0]["operation_id"] == OPERATION


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="Windows journal ownership is not implemented")
async def test_engines_on_different_ports_cannot_claim_the_same_journal(isolated_engine):
    first, _engine = isolated_engine
    second = server.create_app(port=PORT + 1)
    second.state.phone_link = None
    second.state.voice = None
    second.state.plugin_dispatcher = None
    second.state.plugin_jobs = None
    second.state.plugin_service_controls = None
    async with first.router.lifespan_context(first):
        assert first.state.mcp_remote_authorization is not None
        async with second.router.lifespan_context(second):
            assert second.state.mcp_remote_authorization is None
            assert first.state.mcp_recovery_journal.snapshot() == []
