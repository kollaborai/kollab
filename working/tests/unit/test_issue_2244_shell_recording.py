"""The shell recording test must not depend on operating-system process lifetimes."""

from pathlib import Path
from runpy import run_path

from kollabor_agent import shell_executor


def test_shell_recording_scenario_survives_expired_processes(monkeypatch):
    # Simulate an environment where real process groups disappear during the test.
    calls = []
    external_group_alive = shell_executor._group_alive

    def unavailable_group_probe(pid):
        calls.append(pid)
        external_group_alive(pid)
        return False

    monkeypatch.setattr(shell_executor, "_group_alive", unavailable_group_probe)
    scenario = run_path(str(Path(__file__).with_name("test_kill_switch_f11.py")))
    scenario["test_tool_shells_are_recorded_pruned_capped_and_published"](monkeypatch)
    assert calls, "unavailable process-group probe was never consulted"
