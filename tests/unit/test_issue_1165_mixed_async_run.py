"""One pytest call can name async engine tests and root tests together (#1165)."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_unmarked_async_engine_tests_run_beside_root_tests():
    named = [
        "packages/kollabor-engine/tests/test_media_routes.py::TestMediaRoutes::test_unknown_and_bad_refs_404",
        "packages/kollabor-engine/tests/test_voice_livekit_runtime.py::test_missing_server_binary_is_runtime_unavailable",
        "tests/test_hub_modules.py::TestScratchpad::test_max_chars_static",
    ]
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *named]
    run = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0 and "3 passed" in run.stdout, run.stdout + run.stderr
