"""Regression coverage for EngineSession history, cancellation and adoption."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import kollabor_engine.session as session_module
import pytest
from kollabor_engine.daemon_pool import DaemonPool
from kollabor_engine.session import EngineSession


def _daemon(state, *, alive=False):
    events = asyncio.Queue()
    return SimpleNamespace(
        alive=alive,
        launcher=None,
        state=state,
        subscribe=lambda: events,
        unsubscribe=lambda queue: None,
        fan_out=lambda event: None,
        mark_cancelled=lambda: None,
    )


@pytest.mark.asyncio
async def test_late_disk_seed_does_not_resurrect_authoritatively_cleared_history(
    tmp_path, monkeypatch
):
    session = EngineSession(session_id="s", profile=None, workspace=str(tmp_path))
    session.conversation_id = "conv"
    session._disk_conversation_dir = lambda: tmp_path
    session._disk_seed_id = lambda directory: "conv"
    session.daemon = _daemon(SimpleNamespace(get_conversation=AsyncMock(return_value={"messages": []})))

    reading = asyncio.Event()
    finish_read = asyncio.Event()

    async def late_disk_read(*args):
        reading.set()
        await finish_read.wait()
        return [{"role": "user", "content": "stale disk message"}]

    monkeypatch.setattr(session_module, "read_history_from_disk_async", late_disk_read)
    opening = asyncio.create_task(session.get_history_nonblocking())
    await reading.wait()

    await session.refresh_history()
    assert session._history_authoritative is True
    assert session.history == []

    finish_read.set()
    result = await opening
    assert result["history"] == []
    assert session.history == []


@pytest.mark.asyncio
async def test_limited_disk_response_keeps_full_history_in_the_mirror(tmp_path, monkeypatch):
    session = EngineSession(session_id="s", profile=None, workspace=str(tmp_path))
    session.conversation_id = "conv"
    session._disk_conversation_dir = lambda: tmp_path
    session._disk_seed_id = lambda directory: "conv"
    session.daemon = _daemon(SimpleNamespace(), alive=False)
    disk_messages = [
        {"role": "user", "content": f"message {number}"} for number in range(3)
    ]

    async def read_disk(directory, conversation_id, limit=None):
        return disk_messages[-limit:] if limit else disk_messages

    monkeypatch.setattr(
        session_module,
        "read_history_from_disk_async",
        AsyncMock(side_effect=read_disk),
    )

    result = await session.get_history_nonblocking(limit=1)

    assert [message["content"] for message in result["history"]] == ["message 2"]
    assert [message["content"] for message in session.history] == [
        "message 0", "message 1", "message 2"
    ]


@pytest.mark.asyncio
async def test_incremental_dict_snapshot_preserves_prefix_and_updates_anchor():
    session = EngineSession(session_id="s", profile=None)
    session._raw_history = [
        {"role": "user", "content": "held"},
        {"role": "assistant", "content": "held reply"},
    ]
    session.history = list(session._raw_history)
    session._history_anchor = "old-anchor"
    session.daemon = _daemon(
        SimpleNamespace(
            get_conversation=AsyncMock(
                return_value={
                    "messages": [{"role": "user", "content": "tail"}],
                    "since": 2,
                    "anchor": "new-anchor",
                    "metadata": {},
                }
            )
        )
    )

    await session.refresh_history()

    assert [message["content"] for message in session.history] == [
        "held", "held reply", "tail"
    ]
    assert session._history_anchor == "new-anchor"


@pytest.mark.asyncio
async def test_cancel_failures_are_tracked_without_replacing_the_active_turn():
    session = EngineSession(session_id="s", profile=None)
    state = SimpleNamespace(cancel_current_request=AsyncMock(side_effect=RuntimeError("offline")))
    session.daemon = _daemon(state)
    keep_running = asyncio.Event()
    active_turn = asyncio.create_task(keep_running.wait())
    session._active_turn_task = active_turn

    session.cancel_turn()
    session.cancel_turn("voice-turn")
    assert session._active_turn_task is active_turn

    async def cancel_work_finished():
        while getattr(session, "_cancel_tasks", set()):
            await asyncio.sleep(0)

    await asyncio.wait_for(cancel_work_finished(), timeout=1)
    assert session._active_turn_task is active_turn
    keep_running.set()
    await active_turn


def test_cancel_turn_with_missing_daemon_state_is_safe():
    session = EngineSession(session_id="s", profile=None)
    session.daemon = _daemon(None)

    session.cancel_turn()


@pytest.mark.asyncio
async def test_daemon_closed_clears_pending_permissions():
    events = asyncio.Queue()
    session = EngineSession(session_id="s", profile=None)
    session.daemon = SimpleNamespace(
        alive=True,
        subscribe=lambda: events,
        unsubscribe=lambda queue: None,
    )
    session._pending_permissions[("tool", "permission")] = {
        "tool_id": "tool", "permission_id": "permission"
    }
    tracker = asyncio.create_task(session._track_events())
    events.put_nowait({"type": "daemon_closed"})

    await asyncio.wait_for(tracker, timeout=1)

    assert session._pending_permissions == {}


@pytest.mark.asyncio
async def test_daemon_close_is_not_held_up_by_turn_complete_history_refresh(monkeypatch):
    monkeypatch.setattr(session_module, "HISTORY_REFRESH_TIMEOUT_SECONDS", 60)
    events = asyncio.Queue()
    waiting_for_history = asyncio.Event()

    async def get_conversation(**kwargs):
        waiting_for_history.set()
        await asyncio.Event().wait()

    session = EngineSession(session_id="s", profile=None)
    session.daemon = SimpleNamespace(
        alive=True,
        state=SimpleNamespace(get_conversation=get_conversation),
        subscribe=lambda: events,
        unsubscribe=lambda queue: None,
    )
    session._pending_permissions[("tool", "permission")] = {
        "tool_id": "tool", "permission_id": "permission"
    }
    tracker = asyncio.create_task(session._track_events())
    events.put_nowait({"type": "turn_complete"})
    events.put_nowait({"type": "daemon_closed"})

    await waiting_for_history.wait()
    await asyncio.wait_for(tracker, timeout=1)

    assert session._pending_permissions == {}
    refresh = session._history_refresh_task
    if refresh is not None:
        refresh.cancel()
        with pytest.raises(asyncio.CancelledError):
            await refresh


@pytest.mark.asyncio
async def test_reused_reowned_pool_handle_reports_that_it_was_reused(monkeypatch):
    pool = DaemonPool()
    handle = SimpleNamespace(
        launcher=None,
        pid=1,
        process_started_at=1.0,
        owned=False,
        webui_owned=False,
    )
    pool._live_handle = AsyncMock(return_value=handle)
    pool._daemons["s"] = handle
    monkeypatch.setattr("kollabor_engine.daemon_pool._pid_matches_start_time", lambda *args: True)

    result = await pool.adopt(
        "s", {"daemon_pid": 1, "daemon_started_at": 1.0}, owned=True
    )

    assert result == (handle, True)


@pytest.mark.asyncio
async def test_adopted_session_borrows_a_reused_reowned_handle(monkeypatch):
    handle = _daemon(SimpleNamespace(), alive=True)
    handle.owned = True

    class Pool:
        async def adopt(self, *args, **kwargs):
            return handle, True

    monkeypatch.setattr(session_module, "get_daemon_pool", lambda: Pool())
    monkeypatch.setattr(EngineSession, "_read_agent_facts", AsyncMock())
    monkeypatch.setattr(EngineSession, "_schedule_refresh", lambda *args, **kwargs: None)

    session = await EngineSession.adopt(
        {"session_id": "s", "identity": "identity"}, owned=True, webui_owned=True
    )

    assert session._borrowed_daemon is True
    await session.shutdown(stop_daemon=False)
