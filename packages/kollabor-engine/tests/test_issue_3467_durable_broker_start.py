"""A remote sign-in records its cleanup obligations before side effects."""

import asyncio
import hashlib
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlencode

import psutil
import pytest
from kollabor_engine.mcp_recovery_journal import MCPRecoveryJournal
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.session_context import SessionReadContext

IMAGE = "b" * 12
SERVICE = "d" * 64
STATE = "S" * 43
CALLBACK = "https://callback.example/callback"


def setup_session():
    state = SimpleNamespace(
        begin_fenced_remote_mcp_authorization=AsyncMock(),
        abandon_fenced_remote_mcp_authorization=AsyncMock(),
        fenced_mcp_recovery_scope=AsyncMock(return_value="1:2"),
        fenced_mcp_server_identity=AsyncMock(side_effect=lambda name: hashlib.sha256(name.encode()).hexdigest()),
    )
    daemon = SimpleNamespace(
        pid=os.getpid(), process_started_at=psutil.Process().create_time(), _daemon_image=IMAGE, state=state,
    )
    return SimpleNamespace(daemon=daemon, state=state, _mcp_lock=asyncio.Lock())


def setup_mailbox():
    return SimpleNamespace(
        service_identity=AsyncMock(return_value=SERVICE), arm=AsyncMock(), cancel=AsyncMock(),
        abandon_digest=AsyncMock(),
    )


def challenge(operation):
    return {
        "status": "authorization_required", "attempt_id": operation, "callback_uri": CALLBACK,
        "authorization_url": "https://issuer.example/authorize?" + urlencode({
            "redirect_uri": CALLBACK, "state": STATE,
        }),
    }


@pytest.mark.asyncio
async def test_reserves_before_start_and_persists_digest_before_arm(tmp_path):
    agent, service = setup_session(), setup_mailbox()
    owner = SessionReadContext(owner_id="local", phone_id="fixture")
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        async def begin(name, callback, operation, endpoint, _scope):
            record = journal.snapshot()[0]
            assert (name, callback, record["operation_id"]) == ("server", CALLBACK, operation)
            assert record["agent_id"] == IMAGE and record["service_identity"] == SERVICE
            assert record["server_identity"] == endpoint
            assert record["daemon_settled"] is False and record["state_digest"] is None
            return {
                "status": "authorization_required", "attempt_id": operation, "callback_uri": CALLBACK,
                "authorization_url": "https://issuer.example/authorize?" + urlencode({
                    "redirect_uri": CALLBACK, "state": STATE,
                }),
            }

        async def arm(state, _secret):
            record = journal.snapshot()[0]
            assert state == STATE and record["state_digest"] == hashlib.sha256(STATE.encode()).hexdigest()
            assert record["mailbox_settled"] is False

        agent.state.begin_fenced_remote_mcp_authorization.side_effect = begin
        service.arm.side_effect = arm
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session-one": agent}.get, mailbox=service, journal=journal)
        try:
            result = await broker.start("session-one", "server", owner)
            operation = result["attempt_id"]
            await broker.cancel("session-one", "server", operation, owner)
            agent.state.abandon_fenced_remote_mcp_authorization.assert_awaited_once_with(None, operation)
            service.cancel.assert_awaited_once()
            assert journal.snapshot() == []
        finally:
            await broker.close()


@pytest.mark.asyncio
async def test_start_error_is_cleaned_using_previously_reserved_identifier(tmp_path):
    agent, service = setup_session(), setup_mailbox()
    owner = SessionReadContext(owner_id="local", phone_id="fixture")
    agent.state.begin_fenced_remote_mcp_authorization.side_effect = ValueError("agent response was lost")
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session-one": agent}.get, mailbox=service, journal=journal)
        try:
            with pytest.raises(ValueError):
                await broker.start("session-one", "server", owner)
            assert journal.snapshot() == []
            assert agent.state.abandon_fenced_remote_mcp_authorization.await_count == 1
            assert agent.state.abandon_fenced_remote_mcp_authorization.await_args.args[0] is None
            service.arm.assert_not_awaited()
        finally:
            await broker.close()


@pytest.mark.asyncio
async def test_cancelled_start_fences_even_before_agent_replies(tmp_path):
    agent, service = setup_session(), setup_mailbox()
    owner = SessionReadContext(owner_id="local", phone_id="fixture")
    entered = asyncio.Event()

    async def begin(_name, _callback, _operation, _endpoint, _scope):
        entered.set()
        await asyncio.Event().wait()

    agent.state.begin_fenced_remote_mcp_authorization.side_effect = begin
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session-one": agent}.get, mailbox=service, journal=journal)
        try:
            task = asyncio.create_task(broker.start("session-one", "server", owner))
            await entered.wait()
            operation = journal.snapshot()[0]["operation_id"]
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            agent.state.abandon_fenced_remote_mcp_authorization.assert_awaited_once_with(None, operation)
            assert journal.snapshot() == []
            service.arm.assert_not_awaited()
        finally:
            await broker.close()


@pytest.mark.asyncio
async def test_successful_authorization_retires_record_after_mailbox_delivery(tmp_path):
    agent, service = setup_session(), setup_mailbox()
    owner = SessionReadContext(owner_id="local", phone_id="fixture")

    async def begin(_name, _callback, operation, _endpoint, _scope):
        return challenge(operation)

    agent.state.begin_fenced_remote_mcp_authorization.side_effect = begin
    agent.state.complete_fenced_remote_mcp_authorization = AsyncMock(return_value={"status": "connected"})
    service.poll = AsyncMock(return_value={"state": STATE, "issuer": None, "code": "fixture-code", "error": None})
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session-one": agent}.get, mailbox=service, journal=journal)
        try:
            result = await broker.start("session-one", "server", owner)
            assert len(journal.snapshot()) == 1
            assert await broker.status("session-one", "server", result["attempt_id"], owner) == {"status": "connected"}
            assert journal.snapshot() == []
            agent.state.abandon_fenced_remote_mcp_authorization.assert_not_awaited()
        finally:
            await broker.close()


@pytest.mark.asyncio
async def test_unknown_cleanup_blocks_same_server_but_not_a_sibling(tmp_path):
    agent, service = setup_session(), setup_mailbox()
    owner = SessionReadContext(owner_id="local", phone_id="fixture")
    agent.state.abandon_fenced_remote_mcp_authorization.side_effect = ValueError("unavailable")

    async def begin(name, _callback, operation, _endpoint, _scope):
        if name == "one":
            raise ValueError("start failed")
        return {"status": "connected", "attempt_id": operation, "callback_uri": CALLBACK}

    agent.state.begin_fenced_remote_mcp_authorization.side_effect = begin
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session-one": agent}.get, mailbox=service, journal=journal)
        try:
            with pytest.raises(ValueError):
                await broker.start("session-one", "one", owner)
            assert len(journal.snapshot()) == 1
            with pytest.raises(ValueError, match="cleanup"):
                await broker.start("session-one", "one", owner)
            assert await broker.start("session-one", "two", owner) == {"status": "connected"}
            assert len(journal.snapshot()) == 1
        finally:
            agent.state.abandon_fenced_remote_mcp_authorization.side_effect = None
            await broker.close()


@pytest.mark.asyncio
async def test_concurrent_starts_for_same_server_do_not_both_reserve(tmp_path):
    agent, service = setup_session(), setup_mailbox()
    owner = SessionReadContext(owner_id="local", phone_id="fixture")
    entered, release = asyncio.Event(), asyncio.Event()
    calls = 0

    async def identity():
        nonlocal calls
        calls += 1
        if calls == 1:
            entered.set()
            await release.wait()
        return SERVICE

    async def begin(_name, _callback, operation, _endpoint, _scope):
        return {"status": "connected", "attempt_id": operation, "callback_uri": CALLBACK}

    service.service_identity.side_effect = identity
    agent.state.begin_fenced_remote_mcp_authorization.side_effect = begin
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session-one": agent}.get, mailbox=service, journal=journal)
        first = asyncio.create_task(broker.start("session-one", "server", owner))
        try:
            await entered.wait()
            with pytest.raises(ValueError):
                await broker.start("session-one", "server", owner)
            assert calls == 1
            release.set()
            assert await first == {"status": "connected"}
            assert journal.snapshot() == []
        finally:
            release.set()
            if not first.done():
                first.cancel()
                await asyncio.gather(first, return_exceptions=True)
            await broker.close()


@pytest.mark.asyncio
async def test_alias_of_pending_endpoint_cannot_skip_cleanup(tmp_path):
    agent, service = setup_session(), setup_mailbox()
    endpoint_identity = "f" * 64
    owner = SessionReadContext(owner_id="local", phone_id="fixture")
    agent.state.fenced_mcp_server_identity = AsyncMock(return_value=endpoint_identity)
    agent.state.abandon_fenced_remote_mcp_authorization.side_effect = ValueError("unavailable")

    async def begin(_name, _callback, operation, *_args):
        return {"status": "connected", "attempt_id": operation, "callback_uri": CALLBACK}

    agent.state.begin_fenced_remote_mcp_authorization.side_effect = begin
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        journal.reserve("a" * 32, "session-one", endpoint_identity, IMAGE, agent.daemon.pid,
                        agent.daemon.process_started_at, SERVICE)
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session-one": agent}.get, mailbox=service, journal=journal)
        try:
            with pytest.raises(ValueError, match="cleanup"):
                await broker.start("session-one", "different-name-same-endpoint", owner)
            agent.state.begin_fenced_remote_mcp_authorization.assert_not_awaited()
        finally:
            await broker.close()


@pytest.mark.asyncio
async def test_concurrent_aliases_on_same_daemon_cannot_both_start(tmp_path):
    first, service = setup_session(), setup_mailbox()
    second = SimpleNamespace(daemon=first.daemon, state=first.state, _mcp_lock=asyncio.Lock())
    first.state.fenced_mcp_server_identity = AsyncMock(return_value="f" * 64)
    entered = asyncio.Event()

    async def held_start(_name, _callback, _operation, _endpoint, _scope):
        entered.set()
        await asyncio.Event().wait()

    first.state.begin_fenced_remote_mcp_authorization.side_effect = held_start
    owner = SessionReadContext(owner_id="local", phone_id="fixture")
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        broker = RemoteMCPAuthorizationBroker(
            CALLBACK, {"one": first, "two": second}.get, mailbox=service, journal=journal
        )
        task = asyncio.create_task(broker.start("one", "name-one", owner))
        try:
            await entered.wait()
            with pytest.raises(ValueError, match="cleanup"):
                await broker.start("two", "name-two", owner)
            assert first.state.begin_fenced_remote_mcp_authorization.await_count == 1
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await broker.close()
        assert journal.snapshot() == []


@pytest.mark.asyncio
async def test_start_retries_recovery_when_agent_returns(tmp_path):
    agent = setup_session()
    endpoint_identity = "f" * 64
    agent.state.fenced_mcp_server_identity = AsyncMock(return_value=endpoint_identity)

    async def begin(_name, _callback, operation, _endpoint, _scope):
        return {"status": "connected", "attempt_id": operation, "callback_uri": CALLBACK}

    agent.state.begin_fenced_remote_mcp_authorization.side_effect = begin
    owner = SessionReadContext(owner_id="local", phone_id="fixture")
    with MCPRecoveryJournal(tmp_path / "journal") as journal:
        journal.scope_identity = lambda: "1:2"
        journal.reserve("a" * 32, "session-one", endpoint_identity, IMAGE, agent.daemon.pid,
                        agent.daemon.process_started_at, SERVICE)
        broker = RemoteMCPAuthorizationBroker(CALLBACK, {"session-one": agent}.get, journal=journal)
        try:
            assert await broker.start("session-one", "server", owner) == {"status": "connected"}
            agent.state.abandon_fenced_remote_mcp_authorization.assert_awaited_once_with(None, "a" * 32)
            assert journal.snapshot() == []
        finally:
            await broker.close()
