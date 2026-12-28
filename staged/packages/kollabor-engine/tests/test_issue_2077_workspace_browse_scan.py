"""Workspace browse directory enumeration must not block the engine loop."""

import asyncio
import threading

import pytest
from kollabor_engine.routes import workspaces


@pytest.mark.asyncio
async def test_browse_scan_keeps_event_loop_responsive(monkeypatch, tmp_path):
    loop = asyncio.get_running_loop()
    tick = threading.Event()
    observed = []
    original_scandir = workspaces.os.scandir

    def slow_scandir(path):
        if str(path) == str(tmp_path):
            threading.Event().wait(0.08)
            observed.append(tick.is_set())
        return original_scandir(path)

    monkeypatch.setattr(workspaces, "folder_or_400", lambda _path: str(tmp_path))
    monkeypatch.setattr(workspaces.os, "scandir", slow_scandir)
    loop.call_later(0.01, tick.set)

    await workspaces.browse(path=str(tmp_path))

    assert observed == [True], "workspace browse scan blocked event-loop callbacks"
