"""Issue #3625: the live inbound ACP stdio tests run once in CI on every change."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import yaml

from scripts import repeat_changed_tests as repeat

ROOT = Path(__file__).resolve().parents[2]
OPTION = "--allow-host-process-enumeration"
LIVE_FILE = "tests/integration/test_acp_inbound_stdio.py"


def _command_for(path: str) -> list[str]:
    calls: list[list[str]] = []

    def runner(command: list[str], **_kwargs) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(command, 0)

    repeat.run_test_file(path, 1, runner=runner)
    return calls[0]


def test_the_supporting_python_job_runs_the_live_stdio_tests_with_host_scans() -> None:
    # A source change must run them too, so they belong to a job every change gets, not to the
    # repeat job, which only sees a changed test file.
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
    commands = [str(step.get("run", "")) for step in jobs["supporting_tests"]["steps"]]
    live = [command for command in commands if LIVE_FILE in command]
    assert len(live) == 1
    assert OPTION in live[0] and '-m "not quarantine"' in live[0]


@pytest.mark.parametrize(
    "path, expected",
    [
        ("tests/unit/test_network_halt.py", True),
        # One live run of this file takes about four minutes; twenty do not fit the repeat job.
        (LIVE_FILE, False),
        # The package suites have their own conftest, which does not know the option.
        ("packages/kollabor-engine/tests/test_x.py", False),
    ],
)
def test_ci_repeats_pass_the_host_scan_option_to_the_unit_suite_only(monkeypatch, path, expected) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert (OPTION in _command_for(path)) is expected
