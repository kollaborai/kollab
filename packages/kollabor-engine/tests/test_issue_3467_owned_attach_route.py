"""Adopting a session uses the agent-owned MCP attach transaction."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from kollabor_engine.routes import sessions

from kollabor_rpc.errors import RpcTimeoutError

OPERATION = "a" * 64


@pytest.fixture
def adoption(monkeypatch):
    state = SimpleNamespace(
        mcp_attach_capabilities=AsyncMock(return_value=True),
        test_mcp_server=AsyncMock(return_value={"found": True}),
        reserve_mcp_attach=AsyncMock(return_value=OPERATION),
        begin_reserved_mcp_attach=AsyncMock(return_value=OPERATION),
        attach_mcp_server=AsyncMock(),
        finish_mcp_attach=AsyncMock(),
        rollback_mcp_attach=AsyncMock(return_value={"conflicts": []}),
        get_mcp_attach_status=AsyncMock(return_value={"status": "confirmed"}),
        get_mcp_state=AsyncMock(return_value=SimpleNamespace(
            servers=[SimpleNamespace(name="one", connected=True), SimpleNamespace(name="two", connected=True)],
        )),
        capture_mcp_overrides=AsyncMock(side_effect=AssertionError("legacy snapshot was used")),
        restore_mcp_overrides=AsyncMock(side_effect=AssertionError("legacy restore was used")),
    )
    session = SimpleNamespace(
        session_id="fixture", state=state, _mcp_lock=asyncio.Lock(), mcp_server_names=[],
        user_token=None, to_dict=lambda: {"session_id": "fixture"},
    )

    async def open_session(_request, *, session_id):
        assert session_id == "fixture"
        return session

    monkeypatch.setattr(sessions, "open_named_session", open_session)
    request = SimpleNamespace(headers={})

    async def attach(names):
        return await sessions.create_session(sessions.CreateSessionRequest(session_id="fixture", mcp_servers=names),
                                             request)

    return state, session, attach


@pytest.mark.asyncio
async def test_adoption_uses_owned_attach_and_commits_only_after_confirmation(adoption):
    state, session, attach = adoption
    assert await attach(["one", "two"]) == {"session_id": "fixture"}
    state.reserve_mcp_attach.assert_awaited_once_with(["one", "two"])
    state.begin_reserved_mcp_attach.assert_awaited_once_with(OPERATION, ["one", "two"])
    assert state.attach_mcp_server.await_count == 2
    state.finish_mcp_attach.assert_awaited_once_with(OPERATION)
    state.capture_mcp_overrides.assert_not_awaited()
    assert session.mcp_server_names == ["one", "two"]


@pytest.mark.asyncio
async def test_old_daemon_is_rejected_before_mutation(adoption):
    state, session, attach = adoption
    state.mcp_attach_capabilities.return_value = False
    with pytest.raises(HTTPException) as error:
        await attach(["one"])
    assert error.value.status_code == 409
    state.reserve_mcp_attach.assert_not_awaited()
    state.capture_mcp_overrides.assert_not_awaited()
    assert session.mcp_server_names == []


@pytest.mark.asyncio
async def test_partial_attach_failure_rolls_back_owned_operation(adoption):
    state, session, attach = adoption
    state.attach_mcp_server.side_effect = [None, RuntimeError("fixture")]
    with pytest.raises(HTTPException) as error:
        await attach(["one", "two"])
    assert error.value.status_code == 503
    state.rollback_mcp_attach.assert_awaited_once_with(OPERATION)
    state.restore_mcp_overrides.assert_not_awaited()
    assert session.mcp_server_names == []


@pytest.mark.asyncio
async def test_lost_finish_ack_uses_receipt_and_checks_live_connection(adoption):
    state, session, attach = adoption
    state.finish_mcp_attach.side_effect = RpcTimeoutError("fixture")
    assert await attach(["one"]) == {"session_id": "fixture"}
    state.get_mcp_attach_status.assert_awaited_with(OPERATION)
    state.get_mcp_state.assert_awaited()
    state.rollback_mcp_attach.assert_not_awaited()
    assert session.mcp_server_names == ["one"]


@pytest.mark.asyncio
async def test_lost_finish_with_pending_status_rolls_back(adoption):
    state, session, attach = adoption
    state.finish_mcp_attach.side_effect = RpcTimeoutError("fixture")
    state.get_mcp_attach_status.return_value = {"status": "pending"}
    with pytest.raises(HTTPException) as error:
        await attach(["one"])
    assert error.value.status_code == 503
    state.rollback_mcp_attach.assert_awaited_once_with(OPERATION)
    assert session.mcp_server_names == []


@pytest.mark.asyncio
async def test_lost_begin_ack_rolls_back_reserved_operation(adoption):
    state, session, attach = adoption
    state.begin_reserved_mcp_attach.side_effect = RpcTimeoutError("fixture")
    with pytest.raises(HTTPException) as error:
        await attach(["one"])
    assert error.value.status_code == 503
    state.attach_mcp_server.assert_not_awaited()
    state.rollback_mcp_attach.assert_awaited_once_with(OPERATION)
    assert session.mcp_server_names == []


@pytest.mark.asyncio
async def test_lost_finish_with_disconnected_server_is_not_reported_as_success(adoption):
    state, session, attach = adoption
    state.finish_mcp_attach.side_effect = RpcTimeoutError("fixture")
    state.get_mcp_state.return_value = SimpleNamespace(servers=[SimpleNamespace(name="one", connected=False)])
    with pytest.raises(HTTPException) as error:
        await attach(["one"])
    assert error.value.status_code == 503
    state.rollback_mcp_attach.assert_not_awaited()
    assert session.mcp_server_names == ["one"]


@pytest.mark.asyncio
async def test_lost_rollback_ack_uses_receipt_without_repeating_state_changes(adoption):
    state, session, attach = adoption
    state.attach_mcp_server.side_effect = RuntimeError("fixture")
    state.rollback_mcp_attach.side_effect = RpcTimeoutError("fixture")
    state.get_mcp_attach_status.return_value = {"status": "rolled_back", "conflicts": []}
    with pytest.raises(HTTPException) as error:
        await attach(["one"])
    assert error.value.status_code == 503
    assert "incomplete" not in error.value.detail
    state.rollback_mcp_attach.assert_awaited_once_with(OPERATION)
    assert session.mcp_server_names == []


@pytest.mark.asyncio
async def test_cancellation_waits_for_owned_rollback(adoption):
    state, session, attach = adoption
    entered, release_attach, rollback_entered, release_rollback = (asyncio.Event() for _ in range(4))

    async def connect(_operation, _name):
        entered.set()
        await release_attach.wait()

    async def rollback(_operation):
        rollback_entered.set()
        await release_rollback.wait()
        return {"conflicts": []}

    state.attach_mcp_server.side_effect = connect
    state.rollback_mcp_attach.side_effect = rollback
    task = asyncio.create_task(attach(["one"]))
    try:
        await asyncio.wait_for(entered.wait(), 120)
        task.cancel()
        await asyncio.wait_for(rollback_entered.wait(), 120)
        task.cancel()
        assert not task.done()
        release_rollback.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert session.mcp_server_names == []
    finally:
        release_attach.set()
        release_rollback.set()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_cancellation_during_confirmation_preserves_a_committed_attach(adoption):
    state, session, attach = adoption
    entered, release = asyncio.Event(), asyncio.Event()

    async def finish(_operation):
        entered.set()
        await release.wait()

    state.finish_mcp_attach.side_effect = finish
    task = asyncio.create_task(attach(["one"]))
    try:
        await asyncio.wait_for(entered.wait(), 120)
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert session.mcp_server_names == ["one"]
        state.rollback_mcp_attach.assert_not_awaited()
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_commit_that_wins_a_late_rollback_race_is_recovered(adoption):
    state, session, attach = adoption
    state.finish_mcp_attach.side_effect = RpcTimeoutError("fixture")
    state.rollback_mcp_attach.side_effect = RpcTimeoutError("fixture")
    state.get_mcp_attach_status.side_effect = [{"status": "pending"}, {"status": "confirmed"}]
    assert await attach(["one"]) == {"session_id": "fixture"}
    state.get_mcp_state.assert_awaited_once()
    assert session.mcp_server_names == ["one"]


@pytest.mark.asyncio
async def test_unconfirmed_rollback_is_reported_as_incomplete(adoption):
    state, session, attach = adoption
    state.attach_mcp_server.side_effect = RuntimeError("fixture")
    state.rollback_mcp_attach.side_effect = RpcTimeoutError("fixture")
    state.get_mcp_attach_status.side_effect = RpcTimeoutError("fixture")
    with pytest.raises(HTTPException) as error:
        await attach(["one"])
    assert error.value.status_code == 503
    assert "incomplete" in error.value.detail
    assert session.mcp_server_names == []


@pytest.mark.asyncio
async def test_wrong_begin_acknowledgement_rolls_back(adoption):
    state, session, attach = adoption
    state.begin_reserved_mcp_attach.return_value = "b" * 64
    with pytest.raises(HTTPException) as error:
        await attach(["one"])
    assert error.value.status_code == 503
    state.attach_mcp_server.assert_not_awaited()
    state.rollback_mcp_attach.assert_awaited_once_with(OPERATION)
    assert session.mcp_server_names == []
