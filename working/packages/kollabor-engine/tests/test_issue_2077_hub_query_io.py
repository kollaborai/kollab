"""HubBridge socket queries must not scan presence on the engine event loop."""

import asyncio
import threading

import pytest
from kollabor_engine.hub_bridge import HubBridge


@pytest.mark.asyncio
async def test_query_socket_keeps_presence_scan_off_event_loop(monkeypatch):
    loop = asyncio.get_running_loop()
    callback_ran = asyncio.Event()
    bridge = HubBridge()

    def slow_presence():
        loop.call_soon_threadsafe(callback_ran.set)
        threading.Event().wait(0.08)
        return [{"agent_id": "agent-1", "pid": 1, "socket_path": "/missing.sock"}]

    monkeypatch.setattr(bridge, "_read_presence_files", slow_presence)
    await bridge.query_socket("agent-1", "ping")

    assert callback_ran.is_set(), "query_socket blocked event-loop callbacks during presence scan"


@pytest.mark.asyncio
async def test_query_socket_by_identity_keeps_presence_scan_off_event_loop(monkeypatch):
    loop = asyncio.get_running_loop()
    callback_ran = asyncio.Event()
    bridge = HubBridge()

    def slow_presence():
        loop.call_soon_threadsafe(callback_ran.set)
        threading.Event().wait(0.08)
        return []

    monkeypatch.setattr(bridge, "_read_presence_files", slow_presence)
    await bridge.query_socket_by_identity("lapis", "ping")

    assert callback_ran.is_set(), "query_socket_by_identity blocked event-loop callbacks"

@pytest.mark.asyncio
async def test_query_socket_keeps_socket_stat_off_event_loop(monkeypatch):
    from pathlib import Path

    loop = asyncio.get_running_loop()
    callback_ran = asyncio.Event()
    bridge = HubBridge()
    monkeypatch.setattr(
        bridge,
        "_fresh_agent",
        lambda _agent_id: {
            "agent_id": "agent-1",
            "pid": 1,
            "socket_path": "/missing.sock",
        },
    )

    def slow_exists(path):
        if str(path) == "/missing.sock":
            loop.call_soon_threadsafe(callback_ran.set)
            threading.Event().wait(0.08)
        return False

    monkeypatch.setattr(Path, "exists", slow_exists)
    await bridge.query_socket("agent-1", "ping")

    assert callback_ran.is_set(), "query_socket blocked event-loop callbacks during socket stat"
