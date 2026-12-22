"""Sending a hub message must not scan presence on the engine event loop."""

import asyncio
import threading

import pytest
from kollabor_engine.hub_bridge import HubBridge


@pytest.mark.asyncio
async def test_send_message_keeps_presence_scan_off_event_loop(monkeypatch):
    loop = asyncio.get_running_loop()
    callback_ran = asyncio.Event()
    bridge = HubBridge()
    observed = []

    def slow_presence():
        threading.Event().wait(0.08)
        observed.append(callback_ran.is_set())
        return [{"agent_id": "agent-1", "identity": "lapis"}]

    async def ack(*_args, **_kwargs):
        return {"type": "ack"}

    monkeypatch.setattr(bridge, "_read_presence_files", slow_presence)
    monkeypatch.setattr(bridge, "query_socket", ack)
    loop.call_later(0.01, callback_ran.set)

    assert await bridge.send_message("agent-1", "hello") is True
    assert observed == [True], "send_message blocked event-loop callbacks during presence scan"
