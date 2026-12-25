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
        state=SimpleNamespace(begin_mcp_authorization=begin, cancel_mcp_authorization=cancel),
    )
    registry["agent"] = old_session
    monkeypatch.setattr(sessions, "get_session_registry", lambda: registry)

    with pytest.raises(HTTPException) as error:
        await sessions.begin_mcp_authorization("agent", "server", SimpleNamespace(headers={}))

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
