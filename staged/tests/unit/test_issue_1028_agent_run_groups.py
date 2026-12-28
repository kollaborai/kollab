"""The sidebar groups a running plugin agent by pid (#1028)."""

import os

import psutil
from kollabor_config import plugin_runs
from kollabor_engine.plugin_agent_runs import plugin_names_by_pid


def test_only_live_running_rows_are_named(tmp_path):
    path = tmp_path / "plugin-data" / "demo" / "run" / "runs.json"
    path.parent.mkdir(parents=True)
    me, started = os.getpid(), psutil.Process().create_time()
    plugin_runs.add_row(path, {"run_id": "a", "status": "running", "plugin": "Demo", "pid": me, "started_at": started})
    assert plugin_names_by_pid(tmp_path) == {me: "Demo"}
    plugin_runs.finish_row(path, "a", "done")
    assert plugin_names_by_pid(tmp_path) == {}
