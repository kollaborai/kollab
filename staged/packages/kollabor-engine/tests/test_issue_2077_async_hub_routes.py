"""Regression for HubBridge presence scans in async Hub routes."""

import asyncio
import threading

import pytest
from kollabor_engine.routes import hub


@pytest.mark.asyncio
async def test_hub_agent_listing_keeps_event_loop_responsive(monkeypatch):
    loop = asyncio.get_running_loop()
    canary = asyncio.Event()

    def slow_lookup(*_args, **_kwargs):
        loop.call_soon_threadsafe(canary.set)
        threading.Event().wait(0.08)
        return []

    monkeypatch.setattr(hub._bridge, "get_agents", slow_lookup)

    result = await hub.list_agents()

    assert result == {"agents": [], "count": 0}
    assert canary.is_set(), "hub agent listing blocked event-loop callbacks"
