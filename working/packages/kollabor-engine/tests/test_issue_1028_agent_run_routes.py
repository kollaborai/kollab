"""Engine side of plugin agent runs: start, read, cancel (refs #1028)."""

import asyncio
import json

import pytest
from kollabor_engine import plugin_agent_runs as runs

from kollabor_config import plugin_runs
from kollabor_plugins.agent_runs import Refused
from kollabor_plugins.context import PluginContext


class Pool:
    def __init__(self, fail=False):
        self.fail, self.spawned, self.detached = fail, [], []

    async def spawn(self, session_id, **kwargs):
        if self.fail:
            raise RuntimeError("no")
        self.spawned.append(kwargs)

        class Handle:
            pid, process_started_at = 0, None

        return Handle()

    async def detach(self, session_id):
        self.detached.append(session_id)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    pool = Pool()
    monkeypatch.setattr(runs, "get_daemon_pool", lambda: pool)
    monkeypatch.setattr(runs, "folder_or_400", lambda path: path)
    monkeypatch.setenv("SSH_AUTH_SOCK", "/agent.sock")
    context = PluginContext("demo", tmp_path, tmp_path / "data", {"id": "demo"}, grants=("agents",))
    return context, pool


async def _start(context, **extra):
    started = await runs.start_run(context, {"brief": "go", "folder": str(context.root), **extra}, used_today=0)
    await asyncio.gather(*runs._starting.values())
    return started


def test_start_detaches_with_a_clean_environment(setup):
    context, pool = setup
    started = asyncio.run(_start(context, tools=["file-read"], labels={"pr": "7"}))
    env = pool.spawned[0]["base_env"]
    assert "SSH_AUTH_SOCK" not in env
    assert env["KOLLAB_USAGE_LANE"] == "plugin:demo" and env["KOLLAB_USAGE_PR"] == "7"
    assert json.loads(env["KOLLAB_PLUGIN_RUN_TOOLS"]) == ["file-read"]
    assert env[plugin_runs.RUN_ID_ENV] == started["run_id"]
    assert pool.detached == [started["session_id"]]
    assert runs.get_run(context, started["run_id"])["status"] == "running"


def test_cancel_and_unknown_run(setup):
    context, _ = setup
    started = asyncio.run(_start(context))
    assert runs.cancel_run(context, started["run_id"])["status"] == "cancelled"
    with pytest.raises(Refused) as error:
        runs.get_run(context, "nope")
    assert error.value.status == 404


def test_spawn_failure_is_recorded(setup):
    context, pool = setup
    pool.fail = True
    started = asyncio.run(_start(context))
    assert runs.get_run(context, started["run_id"])["status"] == "failed"


def test_concurrency_and_daily_limits(setup, monkeypatch):
    context, _ = setup
    for _ in range(runs.DEFAULT_MAX_CONCURRENT):
        asyncio.run(_start(context))
    with pytest.raises(Refused) as error:
        asyncio.run(_start(context))
    assert error.value.status == 429
    with pytest.raises(Refused, match="daily token limit"):
        asyncio.run(runs.start_run(context, {"brief": "go", "folder": "/tmp"}, used_today=2_000_000))
