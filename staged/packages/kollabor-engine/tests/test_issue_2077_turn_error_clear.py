"""A successful turn clears its previous error before background refreshes finish."""

import asyncio
from types import SimpleNamespace

import pytest
from kollabor_engine.session import EngineSession


@pytest.mark.asyncio
async def test_successful_turn_clears_error_during_pending_history_refresh() -> None:
    session = EngineSession(
        session_id="turn-error-clear",
        profile=SimpleNamespace(name="fake", model="fake-model", provider="custom"),
    )
    session.last_turn_error = {"message": "provider down", "history_length": 3}
    refresh = asyncio.get_running_loop().create_future()
    session._history_refresh_task = refresh
    session._schedule_refresh = lambda notify=True: None

    session._schedule_turn_completion_refresh("", {})
    completion = next(iter(session._turn_completion_tasks))
    try:
        await asyncio.sleep(0)
        assert session.last_turn_error is None
    finally:
        refresh.set_result(None)
        await completion
