"""The repeat job can run several changed test files at the same time (#1913).

One run after another, 20 runs of every changed file must fit in the job's 30 minutes. With
--jobs above 1 the files run side by side; each file still gets every run, in order.
"""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path

from scripts import repeat_changed_tests as repeat

ROOT = Path(__file__).resolve().parents[2]
FILES = ["tests/unit/test_alpha.py", "tests/unit/test_beta.py", "tests/unit/test_gamma.py"]


def test_cli_repeats_one_file_at_a_time_unless_told_otherwise() -> None:
    assert repeat.build_parser().parse_args(["--base", "main"]).jobs == 1
    assert repeat.build_parser().parse_args(["--base", "main", "--jobs", "4"]).jobs == 4


def test_files_run_at_the_same_time_with_more_than_one_job() -> None:
    together = threading.Barrier(2, timeout=10)
    seen: list[tuple[str, int]] = []

    def run(path: str, runs: int, **_kwargs) -> int:
        seen.append((path, runs))
        together.wait()  # passes only when two files are in flight at once
        return 0

    assert repeat.repeat_files(FILES[:2], 20, jobs=2, run=run) == 0
    assert sorted(seen) == [(FILES[0], 20), (FILES[1], 20)]


def test_one_failing_file_fails_the_command_and_the_others_still_finish() -> None:
    finished: list[str] = []

    def run(path: str, runs: int, **_kwargs) -> int:
        finished.append(path)
        return 3 if path == FILES[1] else 0

    assert repeat.repeat_files(FILES, 20, jobs=3, run=run) == 3
    assert sorted(finished) == FILES


def test_one_job_stops_at_the_first_failing_file_as_before() -> None:
    started: list[str] = []

    def run(path: str, runs: int, **_kwargs) -> int:
        started.append(path)
        return 1 if path == FILES[0] else 0

    assert repeat.repeat_files(FILES, 20, jobs=1, run=run) == 1
    assert started == FILES[:1]


def test_side_by_side_runs_keep_their_output_together(capsys) -> None:
    """Several files printing at once would interleave; a quiet run prints its whole output only when it fails."""

    def runner(command: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
        assert kwargs.get("capture_output") and kwargs.get("text")
        failing = command[-1] == FILES[1]
        return subprocess.CompletedProcess(command, 1 if failing else 0, stdout=f"output of {command[-1]}\n", stderr="")

    assert repeat.run_test_file(FILES[0], 2, runner=runner, quiet=True) == 0
    assert "output of" not in capsys.readouterr().out
    assert repeat.run_test_file(FILES[1], 2, runner=runner, quiet=True) == 1
    captured = capsys.readouterr()
    assert f"output of {FILES[1]}" in captured.out
    assert f"FAILED: {FILES[1]} run 1/2" in captured.err


def test_the_ci_job_repeats_files_side_by_side() -> None:
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    repeat_lines = [line for line in workflow.splitlines() if "repeat_changed_tests.py" in line]
    assert len(repeat_lines) == 2
    assert all('--jobs "$(nproc)"' in line for line in repeat_lines)
