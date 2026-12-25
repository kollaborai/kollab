"""A replaced agent session cannot keep or report a stale MCP sign-in."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from kollabor_engine.routes import sessions


@pytest.mark.asyncio
async def test_session_replacement_cancels_newly_started_authorization(monkeypatch):
    registry = {}
    new_session = object()
    attempt_id = "a" * 32

    async def begin(_name):
        registry["agent"] = new_session
        return {"status": "authorization_required", "attempt_id": attempt_id,
                "authorization_url": "https://auth.example/authorize"}

    cancel = AsyncMock()
    old_session = SimpleNamespace(
        device=None, _mcp_lock=asyncio.Lock(),
        state=SimpleNamespace(begin_mcp_authorization=begin, abandon_mcp_authorization_start=cancel),
    )
    registry["agent"] = old_session
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)

    with pytest.raises(HTTPException) as error:
        await sessions.begin_mcp_authorization("agent", "server", SimpleNamespace(headers={}, scope={"state": {}}))

    assert error.value.status_code == 409
    cancel.assert_awaited_once_with("server", attempt_id)


@pytest.mark.asyncio
async def test_session_replacement_during_status_does_not_report_connected(monkeypatch):
    registry = {}

    async def status(_name, _attempt):
        registry["agent"] = object()
        return "connected"

    registry["agent"] = SimpleNamespace(state=SimpleNamespace(mcp_authorization_status=status))
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    with pytest.raises(HTTPException) as error:
        await sessions.mcp_authorization_status("agent", "server", "a" * 32)
    assert error.value.status_code == 409


@pytest.mark.asyncio
async def test_failed_stale_cancellation_does_not_disclose_details(monkeypatch, caplog):
    registry = {}

    async def begin(_name):
        registry["agent"] = object()
        return {"status": "authorization_required", "attempt_id": "a" * 32}

    cancel = AsyncMock(side_effect=RuntimeError("private-callback-data"))
    registry["agent"] = SimpleNamespace(
        device=None, _mcp_lock=asyncio.Lock(),
        state=SimpleNamespace(begin_mcp_authorization=begin, abandon_mcp_authorization_start=cancel),
    )
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    with pytest.raises(HTTPException) as error:
        await sessions.begin_mcp_authorization("agent", "server", SimpleNamespace(headers={}, scope={"state": {}}))
    assert error.value.status_code == 409
    assert "private-callback-data" not in caplog.text


@pytest.mark.asyncio
async def test_cancelled_request_cleans_up_the_delayed_authorization(monkeypatch):
    started, release, stopped, cleaned = (asyncio.Event() for _ in range(4))

    async def begin(_name):
        started.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            stopped.set()
            raise
        return {"status": "authorization_required", "attempt_id": "a" * 32}

    async def cancel(name, attempt):
        assert (name, attempt) == ("server", "a" * 32)
        cleaned.set()

    session = SimpleNamespace(
        device=None, _mcp_lock=asyncio.Lock(),
        state=SimpleNamespace(begin_mcp_authorization=begin, abandon_mcp_authorization_start=cancel),
    )
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"agent": session})
    request = asyncio.create_task(
        sessions.begin_mcp_authorization("agent", "server", SimpleNamespace(headers={}, scope={"state": {}}))
    )
    clean_wait = asyncio.create_task(cleaned.wait())
    stop_wait = asyncio.create_task(stopped.wait())
    try:
        await asyncio.wait_for(started.wait(), 30)
        request.cancel()
        await asyncio.gather(request, return_exceptions=True)
        release.set()
        completed, _ = await asyncio.wait({clean_wait, stop_wait}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
        assert clean_wait in completed
        assert not stopped.is_set()
    finally:
        request.cancel()
        clean_wait.cancel()
        stop_wait.cancel()
        await asyncio.gather(request, clean_wait, stop_wait, return_exceptions=True)


@pytest.mark.asyncio
async def test_cancellation_cannot_interrupt_stale_session_cleanup(monkeypatch):
    registry = {}
    cleaning, release, stopped, cleaned = (asyncio.Event() for _ in range(4))

    async def begin(_name):
        registry["agent"] = object()
        return {"status": "authorization_required", "attempt_id": "a" * 32}

    async def cancel(_name, _attempt):
        cleaning.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            stopped.set()
            raise
        cleaned.set()

    registry["agent"] = SimpleNamespace(
        device=None, _mcp_lock=asyncio.Lock(),
        state=SimpleNamespace(begin_mcp_authorization=begin, abandon_mcp_authorization_start=cancel),
    )
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    request = asyncio.create_task(
        sessions.begin_mcp_authorization("agent", "server", SimpleNamespace(headers={}, scope={"state": {}}))
    )
    clean_wait = asyncio.create_task(cleaned.wait())
    stop_wait = asyncio.create_task(stopped.wait())
    try:
        await asyncio.wait_for(cleaning.wait(), 30)
        request.cancel()
        await asyncio.gather(request, return_exceptions=True)
        release.set()
        completed, _ = await asyncio.wait({clean_wait, stop_wait}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
        assert clean_wait in completed
        assert not stopped.is_set()
    finally:
        request.cancel()
        clean_wait.cancel()
        stop_wait.cancel()
        await asyncio.gather(request, clean_wait, stop_wait, return_exceptions=True)


@pytest.mark.asyncio
async def test_replaced_session_abandons_immediate_connection(monkeypatch):
    registry = {}

    async def begin(_name):
        registry["agent"] = object()
        return {"status": "connected", "attempt_id": "a" * 32}

    abandon = AsyncMock()
    registry["agent"] = SimpleNamespace(
        device=None, _mcp_lock=asyncio.Lock(),
        state=SimpleNamespace(begin_mcp_authorization=begin, abandon_mcp_authorization_start=abandon),
    )
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)
    with pytest.raises(HTTPException) as error:
        await sessions.begin_mcp_authorization("agent", "server", SimpleNamespace(headers={}, scope={"state": {}}))
    assert error.value.status_code == 409
    abandon.assert_awaited_once_with("server", "a" * 32)


@pytest.mark.asyncio
async def test_successful_immediate_connection_hides_internal_attempt_id(monkeypatch):
    session = SimpleNamespace(
        device=None, _mcp_lock=asyncio.Lock(),
        state=SimpleNamespace(begin_mcp_authorization=AsyncMock(
            return_value={"status": "connected", "attempt_id": "a" * 32},
        )),
    )
    monkeypatch.setattr(sessions, "get_session_registry", lambda: {"agent": session})
    response = await sessions.begin_mcp_authorization(
        "agent", "server", SimpleNamespace(headers={}, scope={"state": {}})
    )
    assert response.body == b'{"status":"connected"}'
