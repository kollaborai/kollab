"""Regression coverage for idle and deadline-driven script refreshes."""

import asyncio
from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from kollabor_tui.status import script_refresh_scheduler as module


@pytest.mark.asyncio
async def test_scheduler_deadlines_and_idle(monkeypatch):
    loop = asyncio.get_running_loop()
    real_time = loop.time
    clock = [real_time()]
    origin = clock[0]
    base = datetime(2020, 1, 1)
    real_sleep = asyncio.sleep
    sleeps = []

    class ClockDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return base + timedelta(seconds=clock[0] - origin)

    async def counted_sleep(delay, *args, **kwargs):
        sleeps.append(delay)
        await real_sleep(delay, *args, **kwargs)

    async def settle():
        for _ in range(12):
            await real_sleep(0)

    async def advance(seconds):
        clock[0] += seconds
        await settle()

    monkeypatch.setattr(loop, "time", lambda: clock[0])
    monkeypatch.setattr(module, "datetime", ClockDateTime)
    monkeypatch.setattr(asyncio, "sleep", counted_sleep)
    scheduler = module.ScriptWidgetRefreshScheduler(AsyncMock())
    await scheduler.start()
    try:
        await settle()
        await advance(10)
        assert sleeps == [], "idle scheduler must not poll with asyncio.sleep"

        calls = []
        await scheduler.schedule_widget("slow", lambda: calls.append("slow"), "5s")
        await settle()
        await advance(4)
        assert calls == []
        await advance(1)
        assert calls == ["slow"]
        assert sleeps == []

        # A new earlier deadline and a once widget interrupt the existing wait.
        await scheduler.schedule_widget("early", lambda: calls.append("early"), "2s")
        await scheduler.schedule_widget("once", lambda: calls.append("once"), "once")
        await settle()
        assert calls == ["slow", "once"]
        await advance(2)
        assert calls == ["slow", "once", "early"]

        scheduler.pause()
        await settle()
        await advance(20)
        assert calls == ["slow", "once", "early"]
        assert sleeps == []
        scheduler.resume()
        await settle()
        assert calls == ["slow", "once", "early", "slow", "early"]
    finally:
        await scheduler.stop()
        monkeypatch.setattr(loop, "time", real_time)
    assert scheduler._task is None


@pytest.mark.asyncio
async def test_failure_does_not_spin_and_stop_interrupts_wait(monkeypatch):
    loop = asyncio.get_running_loop()
    real_time = loop.time
    clock = [real_time()]
    origin = clock[0]
    base = datetime(2020, 1, 1)
    real_sleep = asyncio.sleep

    class ClockDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return base + timedelta(seconds=clock[0] - origin)

    async def settle():
        for _ in range(20):
            await real_sleep(0)

    monkeypatch.setattr(loop, "time", lambda: clock[0])
    monkeypatch.setattr(module, "datetime", ClockDateTime)
    scheduler = module.ScriptWidgetRefreshScheduler(AsyncMock())
    calls = []

    def fail():
        calls.append(1)
        raise ValueError("failed")

    await scheduler.schedule_widget("failure", fail, "1s")
    await scheduler.start()
    await settle()
    clock[0] += 1
    await settle()
    assert len(calls) == 1
    await settle()
    assert len(calls) == 1
    clock[0] += 1
    await settle()
    assert len(calls) == 2
    await scheduler.stop()
    monkeypatch.setattr(loop, "time", real_time)
    assert scheduler._task is None
