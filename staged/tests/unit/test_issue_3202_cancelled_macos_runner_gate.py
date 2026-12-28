"""The required ci/tests check goes green only when the macOS sandbox tests ran and passed."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _run_required_tests_gate(macos_result: str) -> subprocess.CompletedProcess[str]:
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
        "UI_STACK_RESULT": "success",
        "RUN_UI_STACK": "true",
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


def test_required_tests_passes_when_every_job_passed():
    result = _run_required_tests_gate("success")

    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("macos_result", ["cancelled", "failure", "skipped", ""])
def test_required_tests_never_passes_without_the_macos_sandbox_tests(macos_result):
    # A job that never got a machine ends as "cancelled". Its tests did not run,
    # so the required check must not go green (#3202).
    result = _run_required_tests_gate(macos_result)

    assert result.returncode != 0
    assert f"macOS '{macos_result}'" in result.stdout
