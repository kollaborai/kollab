"""The root pytest configuration must fail on unawaited assertion coroutines."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _run_probe(tmp_path: Path, source: str) -> subprocess.CompletedProcess[str]:
    probe = tmp_path / "test_probe.py"
    probe.write_text(source, encoding="utf-8")
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-c",
            str(REPO_ROOT / "pyproject.toml"),
            "-q",
            "-p",
            "no:cacheprovider",
            "-n",
            "2",
            str(probe),
        ],
        check=False,
        capture_output=True,
        cwd=REPO_ROOT,
        env=os.environ.copy(),
        text=True,
    )


def test_unawaited_assertion_fails_with_project_pytest_config(tmp_path: Path) -> None:
    result = _run_probe(
        tmp_path,
        """
import gc

def test_assertion_is_not_silently_skipped():
    async def assertion():
        assert False, 'this assertion was never awaited'
    assertion()
    gc.collect()
""",
    )

    assert result.returncode != 0, result.stdout + result.stderr
    assert "PytestUnraisableExceptionWarning" in result.stdout + result.stderr


def test_awaited_assertion_and_cancellation_pass_with_project_config(
    tmp_path: Path,
) -> None:
    result = _run_probe(
        tmp_path,
        """
import asyncio
import pytest

@pytest.mark.asyncio
async def test_assertion_is_awaited():
    async def assertion():
        assert True
    await assertion()

@pytest.mark.asyncio
async def test_cancelled_coroutine_is_awaited():
    async def assertion():
        assert False, 'cancelled before it starts'
    task = asyncio.create_task(assertion())
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
""",
    )

    assert result.returncode == 0, result.stdout + result.stderr
