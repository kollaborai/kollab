"""The dev reattach scenario works with dependencies in separate source roots."""

import os
import subprocess
import sys
from pathlib import Path


def test_dev_reattach_with_workspace_package_paths(tmp_path):
    root = Path(__file__).resolve().parents[3]
    package_sources = [root / "packages" / name / "src" for name in (
        "kollabor-plugins", "kollabor-config", "kollabor-events",
    )]
    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "KOLLAB_NO_KEYRING": "1",
        "PYTHONPATH": os.pathsep.join(map(str, [*package_sources, root])),
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
    }
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "tests/unit/plugins/test_dev_reattach.py"],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
