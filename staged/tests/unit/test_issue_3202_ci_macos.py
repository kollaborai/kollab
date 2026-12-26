"""The required macOS jobs use the configured runner for repository-owned work."""

import importlib.util
import os
import socket
import subprocess
import tempfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_sandbox_job_routes_forks_to_hosted_and_isolates_the_host():
    workflow = yaml.load(
        (ROOT / ".github/workflows/ci.yml").read_text(), Loader=yaml.BaseLoader
    )
    job = workflow["jobs"]["agent_shell_sandbox_macos"]
    route = job["runs-on"]
    assert "github.event_name != 'pull_request'" in route
    assert "github.event.pull_request.head.repo.full_name == github.repository" in route
    assert '["self-hosted","macOS","ARM64","kollab-ci-macos-arm64"]' in route
    assert "|| 'macos-15-intel'" in route
    assert job["name"] == "ci/agent-shell-sandbox-macos"
    steps = job["steps"]
    checkout = next(step for step in steps if step.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["clean"] == "false"
    assert checkout["with"]["set-safe-directory"] == "false"
    assert "github.run_attempt" in checkout["with"]["path"]
    hosted_setup = next(step for step in steps if step.get("uses", "").startswith("actions/setup-python@"))
    assert hosted_setup["if"] == "runner.environment == 'github-hosted'"
    isolated = next(step for step in steps if step.get("name") == "Isolate the self-hosted job")
    assert isolated["if"] == "runner.environment == 'self-hosted'"
    for path in ("HOME=", "GH_CONFIG_DIR=", "UV_CACHE_DIR=", "UV_PYTHON_INSTALL_DIR="):
        assert path in isolated["run"]
    gate = workflow["jobs"]["required_tests"]
    assert "agent_shell_sandbox_macos" in gate["needs"]


def test_screenshot_job_uses_self_hosted_without_modifying_host_packages():
    workflow = yaml.load(
        (ROOT / ".github/workflows/readme-shots.yml").read_text(), Loader=yaml.BaseLoader
    )
    job = workflow["jobs"]["capture"]
    checkout = next(step for step in job["steps"] if step.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["clean"] == "false"
    assert checkout["with"]["set-safe-directory"] == "false"
    assert "github.run_attempt" in checkout["with"]["path"]
    route = job["runs-on"]
    assert "github.event.pull_request.head.repo.full_name == github.repository" in route
    assert "kollab-ci-macos-arm64" in route
    assert "|| 'macos-15'" in route
    for action in ("actions/setup-python@", "actions/setup-node@"):
        setup = next(step for step in job["steps"] if step.get("uses", "").startswith(action))
        assert setup["if"] == "runner.environment == 'github-hosted'"
    install = next(step for step in job["steps"] if step.get("name") == "Install video encoder")
    assert install["if"] == "runner.environment == 'github-hosted'"
    isolated = next(step for step in job["steps"] if step.get("name") == "Isolate the self-hosted job")
    assert isolated["if"] == "runner.environment == 'self-hosted'"
    assert 'node_bin="$HOME/.nvm/versions/node/v24.18.0/bin"' in isolated["run"]


@pytest.mark.skipif(os.name == "nt", reason="Unix socket paths")
def test_deep_runner_home_uses_a_short_private_scratch_directory():
    spec = importlib.util.spec_from_file_location("readme_shots_runner", ROOT / "scripts/readme_shots/run.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    long_home = Path("/Users/runner") / ("a" * 90)
    assert runner.scratch_parent(long_home) == Path("/tmp")
    assert runner.scratch_parent(Path("/Users/runner")) == Path("/Users/runner/.rv")
    with tempfile.TemporaryDirectory(prefix="readme-shots-", dir=runner.scratch_parent(long_home)) as work:
        endpoint = Path(work) / "hs" / "0123456789ab" / "koordinator.sock"
        endpoint.parent.mkdir(parents=True)
        assert len(os.fsencode(endpoint)) < 104
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            server.bind(str(endpoint))


@pytest.mark.parametrize(
    ("workflow_path", "job_name"),
    [(".github/workflows/ci.yml", "agent_shell_sandbox_macos"), (".github/workflows/readme-shots.yml", "capture")],
)
def test_checkout_link_is_scoped_and_rejects_a_changed_target(tmp_path, workflow_path, job_name):
    workflow = yaml.load((ROOT / workflow_path).read_text(), Loader=yaml.BaseLoader)
    steps = workflow["jobs"][job_name]["steps"]
    prepare_step = next(step for step in steps if step.get("name") == "Prepare temporary checkout")
    cleanup_step = next(step for step in steps if step.get("name") == "Remove temporary checkout link")
    assert prepare_step["id"] == "checkout_path"
    assert "steps.checkout_path.outputs.created == 'true'" in cleanup_step["if"]
    prepare = prepare_step["run"]
    cleanup = cleanup_step["run"]
    workspace, runner_temp = tmp_path / "workspace", tmp_path / "temp"
    workspace.mkdir()
    runner_temp.mkdir()
    env = {**os.environ, "GITHUB_WORKSPACE": str(workspace), "RUNNER_TEMP": str(runner_temp),
           "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_JOB": job_name,
           "GITHUB_OUTPUT": str(tmp_path / "outputs")}
    link = workspace / f"ci-123-1-{job_name}"
    target = runner_temp / link.name
    subprocess.run(["bash", "-c", prepare], env=env, check=True)
    assert link.is_symlink() and link.resolve() == target
    assert (tmp_path / "outputs").read_text() == "created=true\n"
    link.unlink()
    link.symlink_to(workspace)
    rejected = subprocess.run(["bash", "-c", cleanup], env=env, capture_output=True)
    assert rejected.returncode != 0
    assert link.is_symlink() and link.resolve() == workspace
    link.unlink()
    link.symlink_to(target)
    subprocess.run(["bash", "-c", cleanup], env=env, check=True)
    assert not link.exists() and target.is_dir()
