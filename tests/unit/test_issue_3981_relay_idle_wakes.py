import asyncio
from collections import deque
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from plugins.hub import relay_agent
from plugins.hub.relay_agent import RelayAgentBridge


def bridge():
    b = RelayAgentBridge.__new__(RelayAgentBridge)
    b._closed = False
    b._wake = asyncio.Event()
    b.commands = None
    b.peer_mesh = None
    b.active = None
    b._local_pending = deque()
    b._pending_remote_cancellation = None
    b.store = None
    b.plugin = SimpleNamespace(event_bus=None, _identity=SimpleNamespace(agent_id="agent", identity="agent"))
    b._ensure_owner = AsyncMock()
    b._tick = AsyncMock()
    return b


@pytest.mark.asyncio
@pytest.mark.parametrize("work", ["idle", "active", "local", "model", "cancel", "queued"])
async def test_loop_interval_with_injected_clock(monkeypatch, work):
    b = bridge()
    if work == "active":
        b.active = object()
    elif work == "local":
        b._local_pending.append(object())
    elif work == "model":
        b.plugin.event_bus = SimpleNamespace(get_service=lambda _: SimpleNamespace(is_processing=True))
    elif work == "cancel":
        b._pending_remote_cancellation = ("task", 1)
    elif work == "queued":
        b.store = SimpleNamespace(queued=lambda _: [{"id": "task"}])
    clock = SimpleNamespace(now=0.0)
    delays = []

    async def advance(delay):
        delays.append(delay)
        clock.now += delay
        if clock.now >= 10 - 1e-9:
            b._closed = True

    async def wait_for(awaitable, timeout):
        awaitable.close()
        await advance(timeout)
        raise asyncio.TimeoutError

    monkeypatch.setattr(relay_agent, "time", SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(asyncio, "sleep", advance)
    monkeypatch.setattr(asyncio, "wait_for", wait_for)
    await b._run()
    if work == "idle":
        assert b._tick.await_count <= 11
        assert max(delays) <= 1
    else:
        assert b._tick.await_count >= 50
        assert max(delays) <= 0.2


@pytest.mark.asyncio
async def test_delivery_wakes_waiting_loop():
    b = bridge()
    entered = asyncio.Event()
    second = asyncio.Event()

    async def tick():
        if entered.is_set():
            second.set()
        else:
            entered.set()

    b._tick = tick
    b._state = lambda: None
    b.store = SimpleNamespace(
        queued=lambda _: [],
        task=lambda _: {"id": "message", "state": "queued", "agent_id": "agent", "agent_name": "agent"},
    )
    task = asyncio.create_task(b._run())
    try:
        await entered.wait()
        await asyncio.sleep(0)
        await b._rpc_deliver({"id": "message"})
        await asyncio.wait_for(second.wait(), timeout=0.1)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_close_wakes_waiting_loop():
    b = bridge()
    entered = asyncio.Event()
    b._tick = AsyncMock(side_effect=entered.set)
    b._membership_start_tasks = set()
    b._close_task = None
    b._close_resources = AsyncMock()
    task = asyncio.create_task(b._run())
    try:
        await entered.wait()
        await asyncio.sleep(0)
        await b.close()
        await asyncio.wait_for(task, timeout=0.1)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
