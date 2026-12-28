"""The screenshot runner must not terminate itself during scratch cleanup."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def test_cleanup_does_not_terminate_runner(tmp_path):
    runner = Path(__file__).resolve().parents[2] / "scripts" / "readme_shots" / "run.py"
    code = (
        "import importlib.util, os; from pathlib import Path; "
        f"path=Path({str(runner)!r}); "
        "spec=importlib.util.spec_from_file_location('readme_shots_run', path); "
        "module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module); "
        "module.terminate_owned(Path(os.environ['HOME']), []); print('runner survived')"
    )
    env = {**os.environ, "HOME": str(tmp_path / "scratch")}
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=10
    )

    assert result.returncode == 0, f"cleanup exited runner with {result.returncode}"
    assert result.stdout.strip() == "runner survived"
