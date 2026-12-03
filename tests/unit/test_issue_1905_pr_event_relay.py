"""No workflow uses pull_request_target; a permission-less relay wakes the privileged ones (#1905).

GitHub blocks pull_request_target on public repositories. pull_request runs the PR's own copy of a
workflow, so the relay holds nothing, and the default-branch copies of the gates wake on its workflow_run.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
RELAY = "PR events relay"


def _workflow(name: str) -> dict:
    return yaml.load((WORKFLOWS / name).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def test_no_workflow_is_triggered_by_pull_request_target() -> None:
    blocked = sorted(
        path.name
        for path in WORKFLOWS.glob("*.yml")
        if "pull_request_target" in (yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)["on"] or {})
    )
    assert blocked == []


def test_the_relay_holds_no_permissions_and_runs_no_actions() -> None:
    relay = _workflow("pr-events-relay.yml")
    assert relay["name"] == RELAY
    assert set(relay["on"]) == {"pull_request"}
    # The title and body are graded by the definition-of-done check, so an edit has to wake it.
    assert set(relay["on"]["pull_request"]["types"]) == {
        "opened", "synchronize", "reopened", "ready_for_review", "edited"
    }
    assert relay["permissions"] == {}
    for job in relay["jobs"].values():
        assert "permissions" not in job
        assert "timeout-minutes" in job
        assert all("uses" not in step for step in job["steps"])


def test_the_gates_wake_on_the_relay_from_the_default_branch() -> None:
    for name in ("pr-gates-dod.yml", "pr-overlap.yml", "auto-merge.yml"):
        trigger = _workflow(name)["on"]["workflow_run"]
        assert RELAY in trigger["workflows"], name
        assert trigger["types"] == ["completed"], name


def test_label_changes_wake_the_merge_bot_through_its_own_relay() -> None:
    relay = _workflow("auto-merge-relay.yml")
    assert set(relay["on"]["pull_request"]["types"]) == {"labeled", "unlabeled"}
    assert relay["permissions"] == {}
    assert relay["name"] in _workflow("auto-merge.yml")["on"]["workflow_run"]["workflows"]


def test_the_gates_find_the_pull_request_of_a_relayed_event() -> None:
    for name, job in (("pr-gates-dod.yml", "dod"), ("pr-overlap.yml", "detect")):
        step = _workflow(name)["jobs"][job]["steps"][-1]
        assert "github.event.workflow_run.pull_requests[0].number" in step["env"]["PR_NUMBER"], name
        assert "github.event.workflow_run.head_sha" in step["env"]["EVENT_HEAD_SHA"], name
        # A fork's run lists no pull requests, so the number is looked up from the head commit.
        assert "commits/$EVENT_HEAD_SHA/pulls" in step["run"], name
        assert "github.event" not in step["run"], name


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash is required")
@pytest.mark.parametrize(
    ("number", "sha", "expected"),
    [
        ("12", "a" * 40, "ran 12"),  # the run names its pull request
        ("", "b" * 40, "ran 77"),  # a fork's run: looked up from the head commit
        ("", "", "No open pull request for this event."),  # nothing to look up
        ("", "c" * 40, "No open pull request for this event."),  # the commit has no open pull request
    ],
)
@pytest.mark.parametrize(("name", "job"), [("pr-gates-dod.yml", "dod"), ("pr-overlap.yml", "detect")])
def test_the_gate_step_resolves_the_pull_request_number(tmp_path: Path, name, job, number, sha, expected) -> None:
    stubs = tmp_path / "bin"
    stubs.mkdir()
    # gh answers the head-commit lookup: one open pull request for the "b" commit, none for any other.
    (stubs / "gh").write_text(
        '#!/usr/bin/env bash\ncase "$2" in */commits/' + "b" * 40 + '/pulls) echo 77 ;; esac\n', encoding="utf-8"
    )
    for tool in ("python", "python3"):
        (stubs / tool).write_text('#!/usr/bin/env bash\necho "ran ${PR_NUMBER}"\n', encoding="utf-8")
    for stub in stubs.iterdir():
        stub.chmod(0o755)
    step = _workflow(name)["jobs"][job]["steps"][-1]
    env = {
        "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "REPO": "o/r",
        "GH_REPO": "o/r",
        "PR_NUMBER": number,
        "EVENT_HEAD_SHA": sha,
    }
    # The stubbed interpreter prints the number it inherits, as the real scripts read it.
    script = step["run"].replace("${{ github.repository }}", "o/r")
    proc = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip().splitlines()[-1] == expected
