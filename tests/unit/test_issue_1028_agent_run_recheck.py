"""Second review pass (#1028): nothing answers for the user, and a run's daemon counts until it is gone."""

import time
from datetime import datetime
from types import SimpleNamespace

from kollabor_agent.permissions.manager import PermissionManager
from kollabor_config import plugin_runs

from kollabor_engine import plugin_agent_runs
from kollabor_engine.routes.plugins import _reconcile_finished_runs


def test_ask_ignores_the_disabled_switch_and_session_approvals():
    manager = object.__new__(PermissionManager)
    manager._config = SimpleNamespace(get=lambda key, default=None: False)
    manager.use_saved_approvals = False
    manager._session_approvals = {"terminal:echo": SimpleNamespace(expires_at=None, scope="session")}
    assert manager._permissions_enabled() is True
    assert manager._session_approval("terminal:echo") is None


def test_a_stopped_run_whose_daemon_lives_still_holds_its_slot(tmp_path, monkeypatch):
    path = tmp_path / "runs.json"
    plugin_runs.add_row(path, {"run_id": "a", "status": "running", "pid": 7, "started_at": 1.0, "input": 0, "output": 0})
    plugin_runs.finish_row(path, "a", "timeout")
    killed = []
    monkeypatch.setattr(plugin_agent_runs, "_pid_matches_start_time", lambda *a: True)
    monkeypatch.setattr(plugin_agent_runs, "_stop_process", lambda row: killed.append(row["run_id"]))
    assert plugin_agent_runs._lingering(path) == 1
    assert killed == []  # inside the grace period
    monkeypatch.setattr(time, "time", lambda: datetime(2100, 1, 1).timestamp())
    plugin_agent_runs._lingering(path)
    assert killed == ["a"]  # still alive long after: signalled again, even after an engine restart


def test_cancel_while_spawning_is_counted_with_its_late_usage(tmp_path):
    path = tmp_path / "runs.json"
    plugin_runs.add_row(path, {"run_id": "a", "status": "running", "pid": 0, "input": 0, "output": 0})
    plugin_runs.finish_row(path, "a", "cancelled")
    plugin_agent_runs._starting["a"] = object()
    try:
        _reconcile_finished_runs(tmp_path)
        assert not list(tmp_path.glob("usage-*.json"))  # not counted while it is still starting
    finally:
        plugin_agent_runs._starting.pop("a")
    plugin_runs.set_process(path, "a", 99, 1.0)
    assert plugin_runs.read_row(path, "a")["pid"] == 99
