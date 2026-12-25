"""Restart cleanup requires independent agent and mailbox acknowledgements."""

import asyncio
import hashlib
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import psutil
import pytest
from kollabor_engine.mcp_recovery_journal import MCPRecoveryJournal
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.session_context import SessionReadContext

OPERATION = "a" * 32
IMAGE = "b" * 12
SERVER = hashlib.sha256(b"server").hexdigest()
SERVICE = "d" * 64
STATE_DIGEST = "e" * 64
CALLBACK = "https://callback.example/callback"


def session(image=IMAGE):
    state = SimpleNamespace(
        abandon_fenced_remote_mcp_authorization=AsyncMock(),
        fenced_mcp_recovery_scope=AsyncMock(return_value="1:2"),
        fenced_mcp_server_identity=AsyncMock(side_effect=lambda name: hashlib.sha256(name.encode()).hexdigest()),
    )
    daemon = SimpleNamespace(
        pid=os.getpid(), process_started_at=psutil.Process().create_time(), _daemon_image=image, state=state,
    )
    return SimpleNamespace(daemon=daemon, state=state, _mcp_lock=asyncio.Lock())


def reserve(journal, agent, operation=OPERATION, *, mailbox=True):
    journal.reserve(operation, "session-one", SERVER, IMAGE, agent.daemon.pid, agent.daemon.process_started_at, SERVICE)
    if mailbox:
        journal.mark_mailbox_arming(operation, STATE_DIGEST)


def mailbox(identity=SERVICE):
    return SimpleNamespace(service_identity=AsyncMock(return_value=identity), abandon_digest=AsyncMock())


@pytest.mark.asyncio
async def test_recovers_without_server_name_or_callback_secrets(tmp_path):
    agent, service = session(), mailbox()
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        reserve(journal, agent)
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session-one": agent}.get, mailbox=service, journal=journal)
        await broker.recover_pending()
        agent.state.abandon_fenced_remote_mcp_authorization.assert_awaited_once_with(None, OPERATION)
        service.abandon_digest.assert_awaited_once_with(STATE_DIGEST)
        assert journal.snapshot() == []


@pytest.mark.asyncio
async def test_changed_daemon_never_receives_cleanup_but_mailbox_is_settled(tmp_path):
    agent, service = session(image="f" * 12), mailbox()
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        reserve(journal, agent)
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session-one": agent}.get, mailbox=service, journal=journal)
        await broker.recover_pending()
        agent.state.abandon_fenced_remote_mcp_authorization.assert_not_awaited()
        service.abandon_digest.assert_awaited_once_with(STATE_DIGEST)
        record = journal.snapshot()[0]
        assert record["daemon_settled"] is False and record["mailbox_settled"] is True


@pytest.mark.asyncio
async def test_changed_callback_service_never_receives_old_digest(tmp_path):
    agent, service = session(), mailbox(identity="f" * 64)
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        reserve(journal, agent)
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session-one": agent}.get, mailbox=service, journal=journal)
        await broker.recover_pending()
        agent.state.abandon_fenced_remote_mcp_authorization.assert_awaited_once_with(None, OPERATION)
        service.abandon_digest.assert_not_awaited()
        record = journal.snapshot()[0]
        assert record["daemon_settled"] is True and record["mailbox_settled"] is False


@pytest.mark.asyncio
async def test_failed_cleanup_is_retryable_and_does_not_repeat_acknowledged_side(tmp_path):
    agent, service = session(), mailbox()
    agent.state.abandon_fenced_remote_mcp_authorization.side_effect = [ValueError("unavailable"), None]
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        reserve(journal, agent)
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session-one": agent}.get, mailbox=service, journal=journal)
        await broker.recover_pending()
        assert len(journal.snapshot()) == 1
        await broker.recover_pending()
        assert journal.snapshot() == []
        assert agent.state.abandon_fenced_remote_mcp_authorization.await_count == 2
        service.abandon_digest.assert_awaited_once_with(STATE_DIGEST)


@pytest.mark.asyncio
async def test_missing_session_is_not_daemon_cleanup_acknowledgement(tmp_path):
    agent, service = session(), mailbox()
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        reserve(journal, agent)
        broker = RemoteMCPAuthorizationBroker(CALLBACK, lambda _session: None, mailbox=service, journal=journal)
        await broker.recover_pending()
        assert journal.snapshot()[0]["daemon_settled"] is False
        service.abandon_digest.assert_awaited_once_with(STATE_DIGEST)


@pytest.mark.asyncio
async def test_restart_recovery_skips_a_live_start(tmp_path):
    agent = session()
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        reserve(journal, agent, mailbox=False)
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session-one": agent}.get, journal=journal)
        broker._starting_operations.add(OPERATION)
        assert await broker.recover_pending() == {"recovered": 0, "pending": 1}
        agent.state.abandon_fenced_remote_mcp_authorization.assert_not_awaited()


@pytest.mark.asyncio
async def test_replacement_during_daemon_cleanup_does_not_settle_record(tmp_path):
    agent, replacement = session(), session(image="f" * 12)
    entered, release = asyncio.Event(), asyncio.Event()

    async def held_cleanup(_name, _operation):
        entered.set()
        await release.wait()

    agent.state.abandon_fenced_remote_mcp_authorization.side_effect = held_cleanup
    sessions = {"session-one": agent}
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        reserve(journal, agent, mailbox=False)
        broker = RemoteMCPAuthorizationBroker(CALLBACK, sessions.get, journal=journal)
        task = asyncio.create_task(broker.recover_pending())
        await entered.wait()
        sessions["session-one"] = replacement
        release.set()
        await task
        assert journal.snapshot()[0]["daemon_settled"] is False
        replacement.state.abandon_fenced_remote_mcp_authorization.assert_not_awaited()


@pytest.mark.asyncio
async def test_unrelated_server_can_start_while_recovery_is_waiting(tmp_path):
    agent = session()
    entered, release = asyncio.Event(), asyncio.Event()

    async def held_cleanup(_name, _operation):
        entered.set()
        await release.wait()

    async def begin(_name, _callback, operation, _endpoint, _scope):
        return {"status": "connected", "attempt_id": operation, "callback_uri": CALLBACK}

    agent.state.abandon_fenced_remote_mcp_authorization.side_effect = held_cleanup
    agent.state.begin_fenced_remote_mcp_authorization = AsyncMock(side_effect=begin)
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        reserve(journal, agent, mailbox=False)
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session-one": agent}.get, journal=journal)
        task = asyncio.create_task(broker.recover_pending())
        try:
            await entered.wait()
            owner = SessionReadContext(owner_id="local", phone_id="fixture")
            assert await broker.start("session-one", "other", owner) == {"status": "connected"}
            assert len(journal.snapshot()) == 1
        finally:
            release.set()
            await task


@pytest.mark.asyncio
async def test_reowned_daemon_recovers_pending_record_after_session_id_changes(tmp_path):
    original = session()
    reowned = SimpleNamespace(daemon=original.daemon, state=original.state, _mcp_lock=asyncio.Lock())
    async def begin(_name, _callback, operation, _endpoint, _scope):
        return {"status": "connected", "attempt_id": operation, "callback_uri": CALLBACK}

    reowned.state.begin_fenced_remote_mcp_authorization = AsyncMock(side_effect=begin)
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        reserve(journal, original, mailbox=False)
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"new-session": reowned}.get, journal=journal)
        owner = SessionReadContext(owner_id="local", phone_id="fixture")
        assert await broker.start("new-session", "server", owner) == {"status": "connected"}
        reowned.state.abandon_fenced_remote_mcp_authorization.assert_awaited_once_with(None, OPERATION)
        assert journal.snapshot() == []


@pytest.mark.asyncio
async def test_recovery_in_progress_blocks_start(tmp_path):
    agent = session()
    entered, release = asyncio.Event(), asyncio.Event()

    async def held_cleanup(_name, _operation):
        entered.set()
        await release.wait()

    agent.state.abandon_fenced_remote_mcp_authorization.side_effect = held_cleanup
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        reserve(journal, agent, mailbox=False)
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session-one": agent}.get, journal=journal)
        task = asyncio.create_task(broker.recover_pending())
        await entered.wait()
        owner = SessionReadContext(owner_id="local", phone_id="fixture")
        with pytest.raises(ValueError):
            await broker.start("session-one", "server", owner)
        release.set()
        await task
