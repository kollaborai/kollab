"""Review findings on plugin agent runs (#1028): approval, tool scope, stopping, late usage, final cap."""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest
from kollabor_agent.permissions.manager import PermissionManager
from kollabor_agent.runtime import get_agent_tool_scope
from kollabor_config import plugin_runs

from kollabor import plugin_run
from kollabor_engine import plugin_agent_runs


@pytest.fixture
def run(tmp_path, monkeypatch):
    path = tmp_path / "runs.json"
    plugin_runs.add_row(path, {"run_id": "r1", "status": "running", "brief": "go", "input": 0, "output": 0,
                               "max_tokens": 10, "deadline": time.time() + 60})
    monkeypatch.setenv(plugin_runs.RUN_FILE_ENV, str(path))
    monkeypatch.setenv(plugin_runs.RUN_ID_ENV, "r1")
    return path


def _drive(monkeypatch, spend=0):
    calls = {}

    async def set_mode(mode, persist=True):
        calls["mode"] = mode

    async def one_turn(app, brief, seconds):
        plugin_runs.guard_from_env().add(spend, 0)
        return {}

    permissions = SimpleNamespace(use_saved_approvals=True)
    executor = SimpleNamespace(set_run_tool_scope=lambda tools: calls.__setitem__("run_tools", tools))
    app = SimpleNamespace(
        _local_state_service=SimpleNamespace(set_approval_mode=set_mode),
        event_bus=SimpleNamespace(get_service=lambda name: permissions),
        llm_service=SimpleNamespace(tool_executor=executor, conversation_history=[]),
    )
    monkeypatch.setattr(plugin_run, "_one_turn", one_turn)
    monkeypatch.setattr(plugin_run.signal, "raise_signal", lambda sig: None)
    asyncio.run(plugin_run.drive(app))
    return calls, permissions


def test_ask_confirms_every_tool_and_ignores_saved_approvals(run, monkeypatch):
    monkeypatch.setenv("KOLLAB_PLUGIN_RUN_APPROVAL", "ask")
    calls, permissions = _drive(monkeypatch)
    assert calls["mode"] == "CONFIRM_ALL" and permissions.use_saved_approvals is False
    manager = object.__new__(PermissionManager)
    manager.use_saved_approvals, manager._project_approvals = False, {"terminal:curl"}
    assert manager._check_project_approval("terminal:curl", "terminal", {}) is None


def test_requested_tools_only_restrict_the_bundle(run, monkeypatch):
    monkeypatch.setenv("KOLLAB_PLUGIN_RUN_TOOLS", json.dumps(["terminal"]))
    calls, _ = _drive(monkeypatch)
    assert calls["run_tools"] == ["terminal"]  # an extra restriction, never a replacement of the bundle's list
    monkeypatch.setenv("KOLLAB_PLUGIN_RUN_TOOLS", json.dumps(["*"]))
    assert get_agent_tool_scope(SimpleNamespace(tools=["file-read"])) == ["file-read"]


def test_last_answer_over_the_limit_is_capped(run, monkeypatch):
    _drive(monkeypatch, spend=12)
    assert plugin_runs.read_row(run, "r1")["status"] == "capped"


def test_usage_arriving_after_cancel_is_kept(run):
    plugin_runs.finish_row(run, "r1", "cancelled")
    plugin_runs.RunGuard(run, "r1").add(1000, 200)
    row = plugin_runs.read_row(run, "r1")
    assert (row["input"], row["result"]["usage"]) == (1000, {"input": 1000, "output": 200})


def test_stop_uses_one_process_object_and_escalates(monkeypatch):
    seen = []

    class Process:
        def __init__(self, pid):
            seen.append("open")

        def terminate(self):
            seen.append("terminate")

        def kill(self):
            seen.append("kill")

    class Timer:
        def __init__(self, delay, action):
            self.action = action

        daemon = False

        def start(self):
            self.action()

    monkeypatch.setattr(plugin_agent_runs.psutil, "Process", Process)
    monkeypatch.setattr(plugin_agent_runs.threading, "Timer", Timer)
    monkeypatch.setattr(plugin_agent_runs, "_pid_matches_start_time", lambda *a: True)
    plugin_agent_runs._stop_process({"pid": 5, "started_at": 1.0})
    assert seen == ["open", "terminate", "kill"]
