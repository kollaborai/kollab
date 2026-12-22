"""Regressions for filesystem work in async workspace routes (#2077)."""

import asyncio
import threading

import kollabor_engine.routes.workspaces as workspaces
import pytest


@pytest.mark.asyncio
async def test_recent_workspace_directory_checks_keep_loop_responsive(monkeypatch):
    loop = asyncio.get_running_loop()
    callback_times = []
    started = loop.time()

    def slow_isdir(_path):
        threading.Event().wait(0.08)
        return True

    monkeypatch.setattr(workspaces.HubBridge, "get_agents", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(workspaces, "_stored", lambda: ["/slow-workspace"])
    monkeypatch.setattr(workspaces, "get_session_registry", lambda: {})
    monkeypatch.setattr(workspaces.os.path, "isdir", slow_isdir)
    loop.call_later(0.01, lambda: callback_times.append(loop.time() - started))

    await workspaces.list_workspaces()
    await asyncio.sleep(0.01)

    assert callback_times and callback_times[0] < 0.05, (
        "recent workspace directory checks blocked event-loop callbacks"
    )
