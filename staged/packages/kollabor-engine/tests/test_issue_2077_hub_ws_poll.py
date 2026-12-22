"""Regressions for asynchronous Hub WebSocket polling (#2077)."""

import asyncio
import threading

import pytest
from kollabor_engine.routes import hub_ws


@pytest.mark.asyncio
async def test_hub_watcher_poll_does_not_block_event_loop(monkeypatch):
    loop = asyncio.get_running_loop()
    canary = asyncio.Event()
    lookup_done = threading.Event()
    lookup_state = {"canary_ran": False}
    calls = 0

    def slow_presence_lookup(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            loop.call_soon_threadsafe(canary.set)
            threading.Event().wait(0.08)
            lookup_state["canary_ran"] = canary.is_set()
            lookup_done.set()
        return []

    monkeypatch.setattr(hub_ws, "POLL_INTERVAL", 0.001)
    monkeypatch.setattr(hub_ws._bridge, "get_agents", slow_presence_lookup)
    watcher = asyncio.create_task(hub_ws._watcher_loop())
    try:
        await asyncio.to_thread(lookup_done.wait, 0.5)
    finally:
        watcher.cancel()
        await watcher

    assert lookup_state["canary_ran"], "hub presence poll held up event-loop callbacks"
