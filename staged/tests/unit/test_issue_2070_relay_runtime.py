"""Regression coverage for relay supervisor liveness and worker recovery (#2070)."""

from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from plugins.hub import relay_runtime
from plugins.hub.relay_runtime import RelayRuntime, RuntimeConfig


def _config(*, unix_socket_dir=None, state_dir=None):
    return RuntimeConfig(
        origin="https://relay.example",
        bind_host="127.0.0.1",
        base_port=19078,
        workers=1,
        health_port=19080,
        node_prefix="relay-test",
        state_dir=state_dir or Path(tempfile.gettempdir()),
        trusted_proxies=(),
        backend={"mode": "external", "cluster": False},
        limits={"max_connections_per_node": 16},
        unix_socket_dir=unix_socket_dir,
    )


@pytest.mark.asyncio
async def test_unhealthy_worker_stop_runs_outside_the_health_route(monkeypatch):
    runtime = RelayRuntime(_config())
    worker = runtime.workers[0]
    runtime.backend_ready = True
    runtime._last_probe = relay_runtime.time.monotonic()
    worker.ready = True
    stopping = asyncio.Event()
    release = asyncio.Event()

    async def slow_stop(_worker):
        stopping.set()
        await release.wait()

    monkeypatch.setattr(runtime, "_stop_worker", slow_stop)
    runtime._stop_worker_in_background(worker)
    await stopping.wait()
    response = await runtime._health(None)
    assert response.status == 200
    release.set()
    await asyncio.gather(*runtime._stop_tasks.values())


@pytest.mark.asyncio
async def test_healthy_uptime_resets_only_consecutive_failures(monkeypatch):
    runtime = RelayRuntime(_config())
    worker = runtime.workers[0]
    worker.total_restarts = 9
    worker.consecutive_failures = 4
    worker.ready = True

    runtime._record_worker_health(worker, 10)
    runtime._record_worker_health(worker, 70)
    worker.process = SimpleNamespace(returncode=1)
    monkeypatch.setattr(relay_runtime.time, "monotonic", lambda: 100)
    await runtime._worker_exited(worker)

    assert worker.consecutive_failures == 1
    assert worker.retry_at == 102
    assert runtime.snapshot()["worker_restarts"] == 10


@pytest.mark.asyncio
async def test_worker_exit_after_sixty_healthy_seconds_resets_backoff(monkeypatch):
    runtime = RelayRuntime(_config())
    worker = runtime.workers[0]
    worker.ready = True
    worker.healthy_since = 10
    worker.consecutive_failures = 4
    worker.process = SimpleNamespace(returncode=1)
    monkeypatch.setattr(relay_runtime.time, "monotonic", lambda: 70.1)

    await runtime._worker_exited(worker)

    assert worker.consecutive_failures == 1
    assert worker.retry_at == 72.1


@pytest.mark.asyncio
async def test_exited_worker_bounds_open_log_task_drain():
    runtime = RelayRuntime(_config())
    worker = runtime.workers[0]
    worker.process = SimpleNamespace(returncode=1)
    worker.log_task = asyncio.create_task(asyncio.Event().wait())

    await asyncio.wait_for(runtime._worker_exited(worker), timeout=3.5)

    assert worker.process is None
    assert worker.total_restarts == 1
    assert worker.consecutive_failures == 1
    assert worker.retry_at > 0
    assert worker.log_task is None


@pytest.mark.asyncio
async def test_unix_health_probes_reuse_worker_session(monkeypatch):
    config = _config(unix_socket_dir=Path(tempfile.gettempdir()))
    runtime = RelayRuntime(config)
    worker = runtime.workers[0]
    worker.process = SimpleNamespace(returncode=None)
    created = []

    class Response:
        status = 200

        class Content:
            async def read(self, _limit):
                return json.dumps(
                    {"status": "ok", "origin": config.origin, "node_id": config.node_id(1)}
                ).encode()

        content = Content()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

    class Session:
        timeout = object()
        closed = False

        def __init__(self, **_kwargs):
            self.get_calls = 0

        def get(self, *_args, **_kwargs):
            self.get_calls += 1
            return Response()

        async def close(self):
            self.closed = True

    def make_session(**kwargs):
        session = Session(**kwargs)
        created.append(session)
        return session

    class Connector:
        def __init__(self, **_kwargs):
            pass

    monkeypatch.setattr(relay_runtime.aiohttp, "ClientSession", make_session)
    monkeypatch.setattr(relay_runtime.aiohttp, "UnixConnector", Connector)
    parent = Session()

    await runtime._worker_health(parent, worker)
    await runtime._worker_health(parent, worker)

    assert worker.ready is True
    assert len(created) == 1
    assert created[0].get_calls == 2
    await created[0].close()


@pytest.mark.asyncio
async def test_status_file_skips_redundant_probe_timestamp_writes(monkeypatch, tmp_path):
    runtime = RelayRuntime(_config(state_dir=tmp_path))
    writes = []

    def write(_path, value):
        writes.append(value)

    monkeypatch.setattr(relay_runtime, "_write_private", write)
    first = {"status": "ok", "checked_at": 1}
    second = {"status": "ok", "checked_at": 2}

    await runtime._write_status(first)
    await runtime._write_status(second)

    assert writes == [json.dumps(first, sort_keys=True) + "\n"]
