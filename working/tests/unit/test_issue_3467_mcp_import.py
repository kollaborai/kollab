"""Subprocesses must import the MCP SDK when tests/unit is on sys.path."""

import os
import subprocess
import sys
from pathlib import Path


def test_mcp_sdk_import_is_not_shadowed_by_unit_test_directory(tmp_path):
    unit_directory = Path(__file__).parent
    repo = unit_directory.parent.parent
    paths = [str(path) for path in sorted(repo.glob("packages/*/src"))] + [str(repo)]
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; sys.path.insert(0, sys.argv[1]); import mcp.client; import kollabor_agent",
            str(unit_directory),
        ],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(paths)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
