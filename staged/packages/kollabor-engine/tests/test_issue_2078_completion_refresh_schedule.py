"""Turn completion scheduling failures must not stop daemon event tracking."""

import asyncio
from types import SimpleNamespace

import pytest
from kollabor_engine.session import EngineSession


@pytest.mark.asyncio
async def test_refresh_schedule_failure_still_processes_daemon_closed(monkeypatch):
    events = asyncio.Queue()
    session = EngineSession(session_id="s", profile=None)
    session.daemon = SimpleNamespace(
        alive=True,
        state=SimpleNamespace(get_conversation=lambda **kwargs: _unavailable()),
        subscribe=lambda: events,
        unsubscribe=lambda queue: None,
    )
    session._pending_permissions[("tool", "permission")] = {
        "tool_id": "tool", "permission_id": "permission"
    }
    monkeypatch.setattr(
        session,
        "_schedule_refresh",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("schedule failed")),
    )
    tracker = asyncio.create_task(session._track_events())
    events.put_nowait({"type": "turn_complete"})
    events.put_nowait({"type": "daemon_closed"})

    await asyncio.wait_for(tracker, timeout=1)

    assert session.total_turns == 1
    assert session._pending_permissions == {}


async def _unavailable():
    raise RuntimeError("daemon unavailable")
