"""The desktop package smoke check must isolate the packaged CLI's home."""

import os
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_packaged_desktop_cli_uses_temporary_home(tmp_path):
    workflow = yaml.safe_load((ROOT / ".github/workflows/binaries.yml").read_text())
    desktop = workflow["jobs"]["desktop"]
    assert "HOME" not in desktop.get("env", {})
    calls = [
        line.strip()
        for step in desktop["steps"]
        for line in step.get("run", "").splitlines()
        if '"$APP/Contents/Resources/kollab"' in line and "--version" in line
    ]
    assert calls, "desktop must check the packaged CLI version"
    app = tmp_path / "app with spaces"
    cli = app / "Contents/Resources/kollab"
    cli.parent.mkdir(parents=True)
    cli.write_text('#!/bin/sh\nprintf "%s" "$HOME" > "$OBSERVED_HOME"\nprintf "kollab 1.2.3\\n"\n')
    cli.chmod(0o755)
    runner_home = tmp_path / "runner home"
    runner_home.mkdir()
    runner_temp = tmp_path / "runner temp"
    runner_temp.mkdir()
    observed = tmp_path / "observed"
    env = {**os.environ, "APP": str(app), "HOME": str(runner_home),
           "RUNNER_TEMP": str(runner_temp), "OBSERVED_HOME": str(observed)}
    for call in calls:
        result = subprocess.run(
            ["bash", "-e", "-c", call + '\nprintf "%s\\n" "$shown"'],
            env=env, text=True, capture_output=True, check=True,
        )
        assert result.stdout.strip() == "kollab 1.2.3"
        actual = Path(observed.read_text())
        assert actual != runner_home, "packaged CLI inherited the runner HOME"
        assert actual.is_dir() and actual.parent == runner_temp
