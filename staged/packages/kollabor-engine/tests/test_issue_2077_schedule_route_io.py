"""Schedule REST routes must keep filesystem work off the engine event loop (#2077)."""

import asyncio
import threading

import pytest
from kollabor_engine.routes import hub


async def _assert_off_loop(monkeypatch, attribute, result, invoke):
    loop = asyncio.get_running_loop()
    loop_thread = threading.get_ident()
    canary = threading.Event()
    observed = []

    def slow(*_args, **_kwargs):
        threading.Event().wait(0.08)
        observed.append((canary.is_set(), threading.get_ident() != loop_thread))
        return result

    monkeypatch.setattr(hub, attribute, slow)
    loop.call_later(0.01, canary.set)
    await invoke()
    assert observed and all(responsive and off_loop for responsive, off_loop in observed), (
        f"{attribute} blocked the event loop: {observed}"
    )


@pytest.mark.asyncio
async def test_schedule_listing_offloads_schedule_rows_read(monkeypatch, tmp_path):
    class FakeRunLog:
        def __init__(self, _path):
            pass

        def last_run(self, _schedule_id):
            return None

    monkeypatch.setattr(hub, "_schedules_dir", lambda: tmp_path)
    monkeypatch.setattr("plugins.hub.schedules.RunLog", FakeRunLog)
    await _assert_off_loop(
        monkeypatch,
        "_load_schedule_rows",
        [],
        hub.list_schedules,
    )


@pytest.mark.asyncio
async def test_schedule_listing_offloads_run_log_reads(monkeypatch, tmp_path):
    loop = asyncio.get_running_loop()
    loop_thread = threading.get_ident()
    canary = threading.Event()
    observed = []

    class FakeRunLog:
        def __init__(self, _path):
            pass

        def last_run(self, _schedule_id):
            threading.Event().wait(0.08)
            observed.append((canary.is_set(), threading.get_ident() != loop_thread))
            return None

    monkeypatch.setattr(hub, "_schedules_dir", lambda: tmp_path)
    monkeypatch.setattr("plugins.hub.schedules.RunLog", FakeRunLog)
    monkeypatch.setattr(hub, "_load_schedule_rows", lambda: [{"id": "schedule"}])
    loop.call_later(0.01, canary.set)
    await hub.list_schedules()
    assert observed == [(True, True)], f"RunLog.last_run blocked the event loop: {observed}"


@pytest.mark.asyncio
async def test_schedule_creation_offloads_disk_backed_helpers(monkeypatch):
    async def save(_rows):
        return "test"

    monkeypatch.setattr(hub, "_save_schedule_rows", save)
    monkeypatch.setattr(hub, "_remember_schedule_rows", lambda _rows: None)
    await _assert_off_loop(
        monkeypatch,
        "_mutable_schedule_rows",
        [],
        lambda: hub.create_schedule(
            hub.ScheduleFields(
                agents=["agent"], prompt="check schedule I/O", interval_seconds=30
            )
        ),
    )


@pytest.mark.asyncio
async def test_schedule_creation_offloads_cache_signature_stat(monkeypatch):
    async def save(_rows):
        return "test"

    monkeypatch.setattr(hub, "_mutable_schedule_rows", lambda: [])
    monkeypatch.setattr(hub, "_save_schedule_rows", save)
    await _assert_off_loop(
        monkeypatch,
        "_remember_schedule_rows",
        None,
        lambda: hub.create_schedule(
            hub.ScheduleFields(
                agents=["agent"], prompt="check schedule cache I/O", interval_seconds=30
            )
        ),
    )


@pytest.mark.asyncio
async def test_schedule_file_fallback_offloads_disk_write(monkeypatch, tmp_path):
    from plugins.hub.schedules import ScheduleStore

    loop = asyncio.get_running_loop()
    loop_thread = threading.get_ident()
    canary = threading.Event()
    observed = []

    def slow_save(_store, _rows):
        threading.Event().wait(0.08)
        observed.append((canary.is_set(), threading.get_ident() != loop_thread))

    monkeypatch.setattr(hub, "_schedules_dir", lambda: tmp_path)
    monkeypatch.setattr(hub._bridge, "get_agents", lambda **_kwargs: [])
    monkeypatch.setattr(ScheduleStore, "save", slow_save)
    loop.call_later(0.01, canary.set)
    result = await hub._save_schedule_rows(
        [
            {
                "id": "schedule",
                "agents": ["agent@device"],
                "prompt": "save schedule",
                "interval_seconds": 30,
                "anchor": 0,
            }
        ]
    )
    assert result == "file"
    assert observed == [(True, True)], f"schedule file write blocked the event loop: {observed}"
