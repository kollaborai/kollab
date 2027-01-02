"""Regression coverage for tmux daemon isolation and fallback detection."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "tests/tmux/lib/test_runner.sh"
ISOLATED = ROOT / "tests/tmux/lib/isolated_home.sh"


def run_spec(tmp_path, spec):
    long_tmp = tmp_path / ("long-temp-" + "x" * 90)
    long_tmp.mkdir(exist_ok=True)
    spec_file = tmp_path / "spec.json"
    spec_file.write_text(json.dumps(spec))
    env = os.environ | {"TMPDIR": str(long_tmp), "KOLLAB_NO_KEYRING": "1"}
    return subprocess.run(["bash", str(RUNNER), str(spec_file)], cwd=ROOT, env=env, text=True, capture_output=True)


def test_runner_socket_path_and_cleanup(tmp_path):
    output = tmp_path / "socket-root"
    result = run_spec(
        tmp_path, {"steps": [{"action": "shell", "command": f'printf %s "$KOLLAB_HUB_SOCKET_ROOT" > {output}'}]}
    )
    assert result.returncode == 0, result.stdout + result.stderr
    root = Path(output.read_text())
    assert len(os.fsencode(root / "0123456789ab" / "daemon.sock")) < 104
    assert not root.exists()


def test_standalone_socket_path_and_cleanup(tmp_path):
    long_tmp = tmp_path / ("long-temp-" + "x" * 90)
    long_tmp.mkdir()
    env = os.environ | {"TMPDIR": str(long_tmp), "REPO_ROOT": str(ROOT), "KOLLAB_NO_KEYRING": "1"}
    result = subprocess.run(
        [
            "bash",
            "-c",
            f'source "{ISOLATED}"; isolated_home_setup; '
            'printf "%s\\n" "$ISOLATED_SOCKET_ROOT"; isolated_home_cleanup',
        ],
        env=env,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    root = Path(result.stdout.splitlines()[0])
    assert len(os.fsencode(root / "0123456789ab" / "daemon.sock")) < 104
    assert not root.exists()


@pytest.mark.skipif(shutil.which("tmux") is None, reason="tmux required")
@pytest.mark.parametrize("allow,expected", [(False, 1), (True, 0)])
def test_fallback_fails_unless_explicitly_allowed(tmp_path, allow, expected):
    fake = tmp_path / "fake-app.sh"
    fake.write_text(
        "#!/bin/sh\nprintf 'falling back to single-process mode\\n"
        "\\033[?1049h\\033[2Jhidden\\033[?1049l\\nREADY3487\\n'\n"
    )
    result = run_spec(
        tmp_path,
        {
            "config": {"command": f"sh {fake}", "app_init_sleep": 0.5, "single_process_ok": allow},
            "steps": [{"action": "start_app"}, {"action": "wait_for", "pattern": "READY3487", "timeout": 20}],
        },
    )
    assert result.returncode == expected, result.stdout + result.stderr
