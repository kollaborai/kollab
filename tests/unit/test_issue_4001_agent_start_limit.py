"""The picture tools wait long enough for an agent on a busy computer and keep the first error visible (#4001)."""

import importlib.util
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts/readme_shots/run.py"


@pytest.fixture
def shots():
    spec = importlib.util.spec_from_file_location("readme_shots_run_4001", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_each_agent_gets_three_minutes_to_start(shots, monkeypatch, tmp_path, capsys):
    started = []

    def run(argv, **options):
        started.append((argv[argv.index("--as") + 1], options["timeout"]))
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(shots.subprocess, "run", run)
    shots.start_agents(tmp_path, tmp_path, {})
    assert started == [(name, 180) for name in ("koordinator", "lapis", "codex", "claude")]
    assert "agent ready claude" in capsys.readouterr().out


def test_an_agent_that_cannot_start_still_stops_the_run(shots, monkeypatch, tmp_path):
    failed = SimpleNamespace(returncode=1, stderr="no model")
    monkeypatch.setattr(shots.subprocess, "run", lambda *_args, **_options: failed)
    with pytest.raises(RuntimeError, match="koordinator: no model"):
        shots.start_agents(tmp_path, tmp_path, {})


def test_a_slow_clean_up_does_not_hide_the_first_error(shots, monkeypatch, tmp_path, capsys):
    def run(argv, **options):
        raise subprocess.TimeoutExpired(argv, options["timeout"])

    monkeypatch.setattr(shots.subprocess, "run", run)
    with pytest.raises(subprocess.TimeoutExpired) as error:
        try:
            shots.start_agents(tmp_path, tmp_path, {})
        finally:
            shots.stop_hub(tmp_path, tmp_path, {})
    assert "koordinator" in error.value.cmd
    assert "hub stop timed out" in capsys.readouterr().out
