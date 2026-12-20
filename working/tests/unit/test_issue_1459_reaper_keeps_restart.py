"""#1459: the dead-session reaper leaves a session alone while its old agent is being replaced.

During Restart Agent for an old agent the session has no daemon for about three
seconds while the replacement starts. The sidebar poll (GET /sessions) runs the
reaper; it used to pop that session and stop the replacement as soon as it attached
(seen live on 2026-12-06: the new daemon got SIGTERM right after attach). After a
failed start the session waits for Try Again, so the reaper must keep it too.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.routes import sessions as session_routes
from kollabor_engine.session import EngineSession


def _session(tmp_path, session_id):
    session = EngineSession(
        session_id=session_id,
        profile=SimpleNamespace(name="default", provider="custom"),
        workspace=str(tmp_path),
        identity="lapis",
    )
    session.daemon = None  # not alive
    session.shutdown = AsyncMock()
    return session


@pytest.mark.asyncio
async def test_reaper_keeps_a_session_whose_agent_is_being_replaced(monkeypatch, tmp_path):
    restarting = _session(tmp_path, "restarting")
    started = asyncio.Event()
    release = asyncio.Event()

    async def restart_in_flight():
        started.set()
        await release.wait()
        return {"restarting": True, "waiting_for_turn": False}

    restarting._restart_task = asyncio.create_task(restart_in_flight())
    await started.wait()
    pending = _session(tmp_path, "pending")
    pending._outdated_restart_pending = True
    dead = _session(tmp_path, "dead")
    registry = {"restarting": restarting, "pending": pending, "dead": dead}
    monkeypatch.setattr(session_routes, "get_session_registry", lambda: registry)

    try:
        await session_routes._reap_dead_sessions()
    finally:
        release.set()
        await restarting._restart_task

    assert set(registry) == {"restarting", "pending"}
    restarting.shutdown.assert_not_awaited()
    pending.shutdown.assert_not_awaited()
    dead.shutdown.assert_awaited_once_with()
