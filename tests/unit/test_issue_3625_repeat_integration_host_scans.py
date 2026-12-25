"""Issue #3625: changed integration tests with the host scan mark run in the repeat job."""

from __future__ import annotations

import subprocess

import pytest

from scripts import repeat_changed_tests as repeat

OPTION = "--allow-host-process-enumeration"


def _command_for(path: str) -> list[str]:
    calls: list[list[str]] = []

    def runner(command: list[str], **_kwargs) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(command, 0)

    repeat.run_test_file(path, 1, runner=runner)
    return calls[0]


@pytest.mark.parametrize(
    "path, expected",
    [
        # tests/conftest.py defines the option for everything under tests/.
        ("tests/integration/test_acp_inbound_stdio.py", True),
        ("tests/unit/test_network_halt.py", True),
        # The package suites have their own conftest, which does not know the option.
        ("packages/kollabor-engine/tests/test_x.py", False),
        ("packages/kollabor-rpc/tests/test_x.py", False),
    ],
)
def test_ci_repeats_pass_the_host_scan_option_to_the_whole_root_suite(monkeypatch, path, expected) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert (OPTION in _command_for(path)) is expected


def test_local_repeats_of_an_integration_file_leave_host_scans_off(monkeypatch) -> None:
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert OPTION not in _command_for("tests/integration/test_acp_inbound_stdio.py")
