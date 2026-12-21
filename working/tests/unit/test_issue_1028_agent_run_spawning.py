"""Third review pass (#1028): a run still being spawned, and a stopped daemon after an engine restart."""

import time

from kollabor_config import plugin_runs

from kollabor_engine import plugin_agent_runs
from kollabor_engine.routes.plugins import _reconcile_finished_runs


def _row(path, **extra):
    plugin_runs.add_row(path, {"run_id": "a", "status": "running", "pid": 0, "input": 0, "output": 0,
                               "created_at": time.time(), "deadline": time.time() + 60, **extra})


def test_cancelled_while_spawning_keeps_its_slot_and_is_not_counted_yet(tmp_path):
    path = tmp_path / "runs.json"
    _row(path, spawning=True)
    plugin_runs.finish_row(path, "a", "cancelled")
    assert plugin_agent_runs._lingering(path) == 1
    _reconcile_finished_runs(tmp_path)  # no in-memory state: the row itself says it is not final
    assert not list(tmp_path.glob("usage-*.json"))
    plugin_runs.set_process(path, "a", 0, None)
    _reconcile_finished_runs(tmp_path)
    assert list(tmp_path.glob("usage-*.json"))


def test_reading_a_stopped_run_signals_its_live_daemon_again(tmp_path, monkeypatch):
    path = tmp_path / "runs.json"
    _row(path, pid=7, started_at=1.0)
    plugin_runs.finish_row(path, "a", "timeout")
    signalled = []
    monkeypatch.setattr(plugin_agent_runs, "_pid_matches_start_time", lambda *a: True)
    monkeypatch.setattr(plugin_agent_runs, "_stop_process", lambda row: signalled.append(row["run_id"]))
    plugin_runs._change(path, lambda rows: (rows[0].update(finished_at=0), True))
    plugin_agent_runs._settle(path, "a")
    assert signalled == ["a"]
