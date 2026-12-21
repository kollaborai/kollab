"""The shell recording test must not depend on operating-system process lifetimes."""

from pathlib import Path
from runpy import run_path

from kollabor_agent import shell_executor


def test_shell_recording_scenario_survives_expired_processes(monkeypatch):
    # Simulate an environment where real process groups disappear during the test.
    monkeypatch.setattr(shell_executor, "_group_alive", lambda _pid: False)
    scenario = run_path(str(Path(__file__).with_name("test_kill_switch_f11.py")))
    scenario["test_tool_shells_are_recorded_pruned_capped_and_published"](monkeypatch)
