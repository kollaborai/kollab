"""Pull requests ask for the project's one Mac only when they touch the agent shell (#3294)."""

import importlib.util
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
JOB = "agent_shell_sandbox_macos"

_spec = importlib.util.spec_from_file_location(
    "ci_changed_lanes_3294", ROOT / "scripts/ci_changed_lanes.py"
)
lanes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lanes)


def _jobs() -> dict:
    text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    return yaml.safe_load(text)["jobs"]


@pytest.mark.parametrize(
    "path",
    [
        "packages/kollabor-agent/src/kollabor_agent/os_sandbox.py",
        "packages/kollabor-agent/src/kollabor_agent/shell_executor.py",
        "packages/kollabor-config/src/kollabor_config/proc_ctl.py",
        "tests/conftest.py",
        "tests/unit/conftest.py",
        "scripts/ci_changed_lanes.py",
        ".github/workflows/ci.yml",
        ".github/actions/setup-env/action.yml",
        "pyproject.toml",
        "uv.lock",
    ],
)
def test_a_change_the_mac_check_can_see_asks_for_the_mac(path):
    assert lanes.mac_sandbox_needed([path]) is True
    assert lanes.mac_sandbox_needed(["docs/guide.md", path]) is True


@pytest.mark.parametrize(
    "path",
    [
        "packages/kollabor-webui/frontend/src/App.tsx",
        "packages/kollabor-voice/agent/run.py",
        "plugins/hub/plugin.py",
        "kollabor/application.py",
        "tests/unit/test_agent_manager.py",
        "docs/guide.md",
        "changes/1.fixed.md",
    ],
)
def test_other_changes_leave_the_mac_free(path):
    assert lanes.mac_sandbox_needed([path]) is False


def test_no_known_paths_asks_for_the_mac():
    assert lanes.mac_sandbox_needed([]) is True


def test_every_test_file_the_mac_job_runs_asks_for_the_mac():
    commands = " ".join(step.get("run", "") for step in _jobs()[JOB]["steps"])
    files = re.findall(r"tests/unit/\w+\.py", commands)

    assert files
    assert [f for f in files if not lanes.mac_sandbox_needed([f])] == []


def test_only_an_explicit_no_from_the_picker_skips_the_mac_job():
    jobs = _jobs()

    assert (
        jobs["supporting_tests"]["outputs"]["mac_sandbox"]
        == "${{ steps.pick.outputs.mac_sandbox }}"
    )
    assert jobs[JOB]["needs"] == ["supporting_tests"]
    # A picker that failed or printed nothing leaves the output empty, so the check still runs.
    assert (
        jobs[JOB]["if"]
        == "${{ !cancelled() && needs.supporting_tests.outputs.mac_sandbox != 'false' }}"
    )


@pytest.mark.skipif(shutil.which("bash") is None, reason="the gate is a bash script")
@pytest.mark.parametrize(
    ("result", "needed", "passes"),
    [
        ("success", "true", True),
        ("success", "", True),
        ("skipped", "false", True),
        ("skipped", "true", False),
        ("skipped", "", False),
        ("failure", "true", False),
        ("failure", "false", False),
        ("cancelled", "false", False),
    ],
)
def test_the_required_check_accepts_a_skipped_mac_job_only_when_not_needed(
    result, needed, passes
):
    (step,) = _jobs()["required_tests"]["steps"]
    # Every other job passed, so only the Mac job decides.
    env = {
        name: "success" if name.endswith("_RESULT") else "true" for name in step["env"]
    }
    env |= {
        "EVENT_NAME": "pull_request",
        "SANDBOX_MACOS_RESULT": result,
        "RUN_SANDBOX_MACOS": needed,
        "PATH": os.environ["PATH"],
    }

    done = subprocess.run(
        ["bash", "-e", "-c", step["run"]], env=env, capture_output=True, text=True
    )

    assert (done.returncode == 0) is passes, done.stdout + done.stderr
    assert "RUN_SANDBOX_MACOS" in step["env"]
