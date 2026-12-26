import asyncio
import contextlib
import sys
from types import SimpleNamespace

import pytest

from kollabor.llm import acp_bridge as bridge
from kollabor.llm.acp_bridge import ACPProfile, ACPRunner
from tests.unit.test_acp_bridge import FAKE_ADAPTER


@pytest.mark.asyncio
@pytest.mark.parametrize("restart_path", ["callback", "exception"])
@pytest.mark.parametrize("cancel_close", [False, True])
async def test_reopen_fences_worker_stuck_in_restart_callback(
    tmp_path, monkeypatch, restart_path, cancel_close
):
    entered = asyncio.Event()
    release = asyncio.Event()
    starts = 0

    async def lifecycle(state, runner):
        nonlocal starts
        if state != "starting":
            return
        starts += 1
        if starts == 2:
            entered.set()
            while not release.is_set():
                try:
                    await release.wait()
                except asyncio.CancelledError:
                    pass

    runner = ACPRunner(
        ACPProfile("owned", (sys.executable, "-c", FAKE_ADAPTER), cwd=str(tmp_path)),
        lifecycle_callback=lifecycle,
    )
    original_start = runner._start_process

    async def isolated_start():
        if starts == 1:
            if restart_path == "exception":
                await lifecycle("starting", runner)
                raise RuntimeError("stale restart failure")
            return await original_start()
        await lifecycle("starting", runner)
        runner.session_id = "synthetic"
        runner._connection = object()
        return "synthetic"

    async def isolated_terminate():
        pass

    def refuse_resolve(*args, **kwargs):
        raise RuntimeError("restart refused")

    monkeypatch.setattr(runner, "_start_process", isolated_start)
    monkeypatch.setattr(runner, "_terminate_process", isolated_terminate)
    monkeypatch.setattr(ACPProfile, "resolve", refuse_resolve)

    async def fail_prompt(*args):
        raise RuntimeError("trigger restart")

    monkeypatch.setattr(runner, "_run_prompt", fail_prompt)
    old_worker = None
    try:
        await runner.start()
        old_worker = runner._worker
        with pytest.raises(RuntimeError, match="trigger restart"):
            await runner.prompt("trigger")
        await asyncio.wait_for(entered.wait(), 5)
        if cancel_close:
            close_entered = asyncio.Event()
            original_put = runner._queue.put_nowait

            def signal_close(item):
                original_put(item)
                if item is None:
                    close_entered.set()

            monkeypatch.setattr(runner._queue, "put_nowait", signal_close)
            close_task = asyncio.create_task(runner.close())
            await asyncio.wait_for(close_entered.wait(), 5)
            close_task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await close_task
        else:
            await runner.close()
        assert not old_worker.done()
        await runner.start()
        new_worker = runner._worker
        assert new_worker is not old_worker
        runner._queue_release.clear()
        queued = runner.admit("new work", request_id="new", source="rpc")
        release.set()
        result = await asyncio.wait_for(asyncio.gather(old_worker, return_exceptions=True), 2)
        assert result == [None] or isinstance(result[0], asyncio.CancelledError)
        assert not new_worker.done()
        assert not queued.future.done()
        runner._queue_release.set()
        runner._queue_changed.set()
        with pytest.raises(RuntimeError, match="trigger restart"):
            await queued.future
    finally:
        release.set()
        await runner.close()
        if old_worker and not old_worker.done():
            old_worker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await old_worker


@pytest.mark.asyncio
async def test_stale_active_worker_cannot_clear_new_turn(tmp_path, monkeypatch):
    runner = ACPRunner(ACPProfile("owned", (sys.executable,), cwd=str(tmp_path)))
    old_entered, old_release = asyncio.Event(), asyncio.Event()
    new_entered, new_release = asyncio.Event(), asyncio.Event()

    async def start_process():
        runner._connection = object()
        runner.session_id = "synthetic"
        return runner.session_id

    async def terminate_process():
        runner._connection = None

    async def run_prompt(admission, generation):
        entered, release = ((old_entered, old_release) if admission.text == "old"
                            else (new_entered, new_release))
        entered.set()
        while not release.is_set():
            try:
                await release.wait()
            except asyncio.CancelledError:
                pass
        return admission.text

    monkeypatch.setattr(runner, "_start_process", start_process)
    monkeypatch.setattr(runner, "_terminate_process", terminate_process)
    monkeypatch.setattr(runner, "_run_prompt", run_prompt)
    old_worker = None
    try:
        await runner.start()
        old_worker = runner._worker
        old = runner.admit("old", request_id="old", source="rpc")
        await asyncio.wait_for(old_entered.wait(), 5)
        await runner.close()
        assert old.future.done()
        old.future.exception()
        await runner.start()
        new = runner.admit("new", request_id="new", source="rpc")
        await asyncio.wait_for(new_entered.wait(), 5)
        old_release.set()
        await asyncio.wait_for(asyncio.gather(old_worker, return_exceptions=True), 5)
        assert runner._active_context is new
        assert runner._active_rpc_task is not None
        assert not runner._active_done.is_set()
        new_release.set()
        assert await asyncio.wait_for(new.future, 5) == "new"
    finally:
        old_release.set()
        new_release.set()
        await runner.close()
        if old_worker and not old_worker.done():
            old_worker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await old_worker


@pytest.mark.asyncio
async def test_close_interrupts_stuck_initial_start_without_blocking_reopen(tmp_path, monkeypatch):
    entered, release = asyncio.Event(), asyncio.Event()
    starts = 0

    async def lifecycle(state, runner):
        nonlocal starts
        if state == "starting":
            starts += 1
            if starts == 1:
                entered.set()
                await release.wait()

    runner = ACPRunner(ACPProfile("owned", (sys.executable,), cwd=str(tmp_path)), lifecycle_callback=lifecycle)
    original_start = runner._start_process

    async def start_process():
        if starts == 0:
            return await original_start()
        runner._connection = object()
        runner.session_id = "new"
        return "new"

    async def terminate_process():
        runner._connection = None

    monkeypatch.setattr(runner, "_start_process", start_process)
    monkeypatch.setattr(runner, "_terminate_process", terminate_process)
    old_start = asyncio.create_task(runner.start())
    try:
        await asyncio.wait_for(entered.wait(), 5)
        await asyncio.wait_for(runner.close(), 5)
        assert await runner.start() == "new"
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await old_start
        assert runner.session_id == "new"
        assert runner._worker is not None and not runner._worker.done()
    finally:
        release.set()
        await asyncio.gather(old_start, return_exceptions=True)
        await runner.close()


@pytest.mark.asyncio
async def test_stale_cancel_cannot_change_reopened_runner(tmp_path, monkeypatch):
    entered, release = asyncio.Event(), asyncio.Event()
    active_release = asyncio.Event()
    runner = ACPRunner(ACPProfile("owned", (sys.executable,), cwd=str(tmp_path)))

    class Connection:
        async def cancel(self, **kwargs):
            entered.set()
            await release.wait()

    async def start_process():
        runner._connection = object()
        runner.session_id = "new"
        return "new"

    async def terminate_process():
        runner._connection = None

    monkeypatch.setattr(runner, "_start_process", start_process)
    monkeypatch.setattr(runner, "_terminate_process", terminate_process)
    runner._connection = Connection()
    runner.session_id = "old"
    runner._replaying = True
    old_active = asyncio.create_task(active_release.wait())
    runner._active_rpc_task = old_active
    cancel_task = asyncio.create_task(runner.cancel())
    try:
        await asyncio.wait_for(entered.wait(), 5)
        await runner.close()
        assert not runner._replaying
        await runner.start()
        new_generation = runner.generation
        runner._cancel_hold = True
        runner._queue_release.clear()
        release.set()
        await asyncio.wait_for(cancel_task, 5)
        assert runner.generation == new_generation
        assert runner.session_id == "new"
        assert runner._cancel_hold
        assert not runner._queue_release.is_set()
        assert not runner._restart_before_next
    finally:
        release.set()
        active_release.set()
        await asyncio.gather(cancel_task, old_active, return_exceptions=True)
        await runner.close()


@pytest.mark.asyncio
@pytest.mark.skipif(bridge.os.name != "posix", reason="exercises POSIX launcher and exec status")
@pytest.mark.parametrize("hold_launch,cancel_close", [(True, False), (True, True), (False, False)])
async def test_close_fences_launch_and_exec_status(tmp_path, monkeypatch, hold_launch, cancel_close):
    launch_entered, launch_release = asyncio.Event(), asyncio.Event()
    status_entered, status_release = asyncio.Event(), asyncio.Event()
    close_entered, teardown_entered = asyncio.Event(), asyncio.Event()
    runner = ACPRunner(ACPProfile("owned", (sys.executable,), cwd=str(tmp_path)))
    old_process = SimpleNamespace(pid=200001)
    new_process = SimpleNamespace(pid=200002)
    new_anchor = SimpleNamespace(close=lambda: None)
    original_start = runner._start_process
    original_close = runner._close_locked
    starts = 0
    cleaned = []

    async def spawn(*args, **kwargs):
        launch_entered.set()
        if hold_launch:
            await launch_release.wait()
        return old_process

    async def read_status(fd):
        status_entered.set()
        await status_release.wait()
        return 0

    async def start_process():
        nonlocal starts
        starts += 1
        if starts == 1:
            return await original_start()
        runner._process = new_process
        runner._group_anchor = new_anchor
        runner._process_group_id = new_process.pid
        runner.session_id = "new"
        return "new"

    async def terminate_locked():
        teardown_entered.set()
        cleaned.append(runner._process)
        runner._process = None
        if runner._group_anchor:
            runner._group_anchor.close()
            runner._group_anchor = None
        runner._process_group_id = None

    async def close_locked():
        close_entered.set()
        await original_close()

    monkeypatch.setattr(runner, "_recover_session_processes", lambda: None)
    monkeypatch.setattr(runner, "_live_owned_processes", lambda: [])
    monkeypatch.setattr(runner, "_owned_process_group_exists", lambda: False)
    monkeypatch.setattr(ACPProfile, "resolve", lambda *a, **k: ((sys.executable,), {}, str(tmp_path)))
    monkeypatch.setattr(bridge.asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(runner, "_read_exec_status", read_status)
    monkeypatch.setattr(runner, "_start_process", start_process)
    monkeypatch.setattr(runner, "_terminate_process_locked", terminate_locked)
    monkeypatch.setattr(runner, "_close_locked", close_locked)
    old_start = asyncio.create_task(runner.start())
    reopen_task = None
    try:
        await asyncio.wait_for(launch_entered.wait(), 5)
        if not hold_launch:
            await asyncio.wait_for(status_entered.wait(), 5)
        close_task = asyncio.create_task(runner.close())
        await asyncio.wait_for(close_entered.wait(), 5)
        if hold_launch:
            assert runner._launch_lock.locked()
            assert not teardown_entered.is_set()
            if cancel_close:
                close_task.cancel()
                assert runner._lifecycle_lock.locked()
                reopen_task = asyncio.create_task(runner.start())
            launch_release.set()
        await asyncio.wait_for(status_entered.wait(), 5)
        if cancel_close:
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(close_task, 5)
        else:
            await asyncio.wait_for(close_task, 5)
        assert cleaned == [old_process]
        if reopen_task is None:
            reopen_task = asyncio.create_task(runner.start())
        assert await asyncio.wait_for(reopen_task, 5) == "new"
        status_release.set()
        with pytest.raises(asyncio.CancelledError):
            await old_start
        assert runner._process is new_process
        assert runner._group_anchor is new_anchor
        assert runner._process_group_id == new_process.pid
        assert runner.session_id == "new"
        assert cleaned == [old_process]
    finally:
        launch_release.set()
        status_release.set()
        await asyncio.gather(old_start, return_exceptions=True)
        await runner.close()


@pytest.mark.asyncio
async def test_cancel_timeout_teardown_waiting_on_launch_cannot_touch_reopen(tmp_path, monkeypatch):
    runner = ACPRunner(ACPProfile("owned", (sys.executable,), cwd=str(tmp_path)))
    wait_entered = asyncio.Event()
    close_entered = asyncio.Event()
    active_release = asyncio.Event()
    raw_lock = asyncio.Lock()

    class ObservedLock:
        async def __aenter__(self):
            wait_entered.set()
            await raw_lock.acquire()

        async def __aexit__(self, *args):
            raw_lock.release()

    class Connection:
        async def cancel(self, **kwargs):
            raise asyncio.TimeoutError

    old_process, new_process = object(), object()
    cleaned = []
    original_close = runner._close_locked

    async def close_locked():
        close_entered.set()
        await original_close()

    async def terminate_locked():
        cleaned.append(runner._process)
        runner._process = None

    async def start_process():
        runner._process = new_process
        runner.session_id = "new"
        return "new"

    runner._launch_lock = ObservedLock()
    runner._process = old_process
    runner._connection = Connection()
    runner.session_id = "old"
    active = asyncio.create_task(active_release.wait())
    runner._active_rpc_task = active
    monkeypatch.setattr(runner, "_close_locked", close_locked)
    monkeypatch.setattr(runner, "_terminate_process_locked", terminate_locked)
    monkeypatch.setattr(runner, "_start_process", start_process)
    await raw_lock.acquire()
    cancel_task = asyncio.create_task(runner.cancel())
    try:
        await asyncio.wait_for(wait_entered.wait(), 5)
        close_task = asyncio.create_task(runner.close())
        await asyncio.wait_for(close_entered.wait(), 5)
        raw_lock.release()
        await asyncio.wait_for(close_task, 5)
        assert cleaned == [old_process]
        await runner.start()
        active_release.set()
        await asyncio.wait_for(cancel_task, 5)
        assert runner._process is new_process
        assert cleaned == [old_process]
    finally:
        if raw_lock.locked():
            raw_lock.release()
        active_release.set()
        await asyncio.gather(cancel_task, active, return_exceptions=True)
        await runner.close()
