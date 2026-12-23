"""#1459: an old agent's hub status says "unknown"; the restart wait asks the agent instead."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from kollabor_engine import session as engine_session
from kollabor_engine.session import EngineSession

# What a v0.21 agent answers to get_status (checked live on 2026-12-06).
UNKNOWN = {"type": "status", "identity": "", "state": "unknown"}


def _session(tmp_path, processing):
    session = EngineSession(
        session_id="s1",
        profile=SimpleNamespace(name="default", provider="custom"),
        workspace=str(tmp_path),
        identity="lapis",
    )
    session.daemon = SimpleNamespace(
        alive=True,
        socket_path="lapis.sock",
        state=SimpleNamespace(get_processing_state=processing),
    )
    return session


def _messenger():
    return SimpleNamespace(request_status=AsyncMock(return_value=UNKNOWN))


@pytest.mark.asyncio
async def test_idle_agent_with_unknown_hub_state_restarts_without_waiting(tmp_path):
    processing = AsyncMock(return_value=SimpleNamespace(is_processing=False, queue_size=0))
    session = _session(tmp_path, processing)

    assert await session._wait_for_outdated_agent_idle(session.daemon, _messenger()) is False
    processing.assert_awaited()


@pytest.mark.asyncio
async def test_busy_agent_with_unknown_hub_state_is_waited_for(monkeypatch, tmp_path):
    monkeypatch.setattr(engine_session, "OUTDATED_AGENT_IDLE_POLL_SECONDS", 0)
    processing = AsyncMock(
        side_effect=[
            SimpleNamespace(is_processing=True, queue_size=0),
            SimpleNamespace(is_processing=False, queue_size=1),
            SimpleNamespace(is_processing=False, queue_size=0),
        ]
    )
    session = _session(tmp_path, processing)

    assert await session._wait_for_outdated_agent_idle(session.daemon, _messenger()) is True
    assert processing.await_count == 3


@pytest.mark.asyncio
async def test_unreadable_processing_state_still_refuses(tmp_path):
    session = _session(tmp_path, AsyncMock(side_effect=RuntimeError("rpc closed")))

    with pytest.raises(ValueError, match="turn state could not be confirmed"):
        await session._wait_for_outdated_agent_idle(session.daemon, _messenger())
