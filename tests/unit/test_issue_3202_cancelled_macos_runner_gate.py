"""Required ci/tests behavior when the macOS runner is unavailable."""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run_required_tests_gate(
    macos_result: str, runner_acquired: str = ""
) -> subprocess.CompletedProcess[str]:
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    required_tests = workflow.split("  required_tests:", 1)[1].split(
        "\n  standards-check:", 1
    )[0]
    run_block = required_tests.split("        run: |\n", 1)[1]
    script_lines = []
    for line in run_block.splitlines():
        if line and not line.startswith("          "):
            break
        script_lines.append(line[10:] if line else "")

    env = {
        "PATH": os.environ["PATH"],
        "CHANGES_RESULT": "success",
        "UNIT_RESULT": "success",
        "HEAVY_RESULT": "success",
        "SUPPORT_PYTHON_RESULT": "success",
        "RUN_VOICE": "true",
        "SUPPORT_VOICE_RESULT": "success",
        "RUN_WEBUI": "true",
        "SUPPORT_WEBUI_RESULT": "success",
        "REPEAT_RESULT": "success",
        "SANDBOX_LINUX_RESULT": "success",
        "SANDBOX_MACOS_RESULT": macos_result,
        "SANDBOX_MACOS_RUNNER_ACQUIRED": runner_acquired,
        "EVENT_NAME": "pull_request",
    }
    return subprocess.run(
        ["bash", "-e", "-o", "pipefail"],
        input="\n".join(script_lines),
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )


def test_required_tests_passes_when_macos_runner_is_cancelled_before_acquisition():
    result = _run_required_tests_gate("cancelled")

    assert result.returncode == 0, result.stdout + result.stderr


def test_required_tests_fails_when_macos_job_is_cancelled_after_runner_acquisition():
    result = _run_required_tests_gate("cancelled", "true")

    assert result.returncode != 0
    assert "macOS 'cancelled'" in result.stdout


def test_required_tests_fails_when_macos_sandbox_tests_fail():
    result = _run_required_tests_gate("failure")

    assert result.returncode != 0
    assert "macOS 'failure'" in result.stdout


def test_required_tests_reads_the_macos_runner_acquisition_output():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    required_tests = workflow.split("  required_tests:", 1)[1].split(
        "\n  standards-check:", 1
    )[0]

    assert (
        "SANDBOX_MACOS_RUNNER_ACQUIRED: ${{ "
        "needs.agent_shell_sandbox_macos.outputs.runner_acquired }}"
    ) in required_tests
