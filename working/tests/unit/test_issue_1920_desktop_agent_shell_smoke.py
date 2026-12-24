"""The desktop release smoke must execute its agent shell commands."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_desktop_smoke_rejects_a_runtime_that_exits_without_running_commands(tmp_path):
    runtime = tmp_path / "no-op-runtime"
    runtime.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    runtime.chmod(0o755)

    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/desktop_agent_shell_smoke.py"), str(runtime)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0, (
        f"release smoke passed without executing either command: stdout={result.stdout!r}"
    )
