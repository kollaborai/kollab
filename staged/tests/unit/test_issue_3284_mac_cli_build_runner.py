"""Apple Silicon release builds run on the project's own Mac runner (#3284)."""

import re
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github/workflows"
WORKFLOW = WORKFLOWS / "binaries.yml"
SELF_HOSTED = "kollab-ci-macos-arm64"
ON_OWN_MAC = "runner.environment == 'self-hosted'"
ON_HOSTED = "runner.environment != 'self-hosted'"

# Every label a job may ask for without waiting for a hosted Apple Silicon Mac.
# Anything else counts as one, so a new label has to be checked and added here.
KNOWN_MACHINES = {
    *("ubuntu-latest", "ubuntu-22.04", "ubuntu-24.04", "ubuntu-24.04-arm"),
    *("windows-latest", "windows-2025", "macos-15-intel"),
    *("self-hosted", "macOS", "ARM64", "kollab-ci-macos-arm64"),
}
# The one computed choice that is known to be safe: our own Mac, or an Intel one
# for pull requests from forks. Any other computed choice has to be added here.
KNOWN_CHOICES = {
    "${{ (github.event_name != 'pull_request' || "
    "github.event.pull_request.head.repo.full_name == github.repository) && "
    """fromJSON('["self-hosted","macOS","ARM64","kollab-ci-macos-arm64"]') || """
    "'macos-15-intel' }}",
}
# GitHub often has no Apple Silicon Mac free, so a job that waits for one can
# stall for good. Only jobs that cannot hold up a release may be listed here.
MAY_WAIT_FOR_A_HOSTED_MAC = {
    ("mobile.yml", "ios"),  # publish.yml does not wait for the phone builds
    ("readme-shots.yml", "capture"),  # pull requests from forks only
    ("uninstall-smoke.yml", "posix"),  # not part of a release
}


def _jobs() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]


def _runners(job: dict) -> dict[str, str]:
    return {
        row["platform"]: row["runner"] for row in job["strategy"]["matrix"]["include"]
    }


def test_both_apple_silicon_jobs_use_the_self_hosted_mac():
    jobs = _jobs()

    assert _runners(jobs["build"])["macos-aarch64"] == SELF_HOSTED
    assert _runners(jobs["desktop"])["macos-aarch64"] == SELF_HOSTED


def test_hosted_python_setup_is_skipped_on_the_self_hosted_mac():
    steps = _jobs()["build"]["steps"]
    setup_python = [s for s in steps if "actions/setup-python" in s.get("uses", "")]
    setup_uv = [s for s in steps if "astral-sh/setup-uv" in s.get("uses", "")]

    assert [s.get("if") for s in setup_python] == [ON_HOSTED]
    assert sorted(s.get("if", "") for s in setup_uv) == [ON_HOSTED, ON_OWN_MAC]
    own = next(s for s in setup_uv if s["if"] == ON_OWN_MAC)
    assert own["with"]["python-version"] == "3.14"
    assert own["with"]["activate-environment"] is True


def test_the_self_hosted_build_gets_a_throwaway_home_before_anything_runs():
    steps = _jobs()["build"]["steps"]
    isolate = next(
        i for i, s in enumerate(steps) if "HOME=$RUNNER_TEMP" in s.get("run", "")
    )

    assert steps[isolate]["if"] == ON_OWN_MAC
    assert not [s for s in steps[:isolate] if "run" in s]


def _labels(job: dict) -> list:
    """Every runner label a job can ask for; None for one that cannot be read."""
    asked = job["runs-on"]
    if isinstance(asked, list):
        return asked
    if not isinstance(asked, str):
        return [None]
    if key := re.fullmatch(r"\$\{\{ matrix\.(\w+) \}\}", asked):
        matrix = job["strategy"]["matrix"]
        values = matrix.get(key[1], [])
        rows = [row[key[1]] for row in matrix.get("include", []) if key[1] in row]
        return [*(values if isinstance(values, list) else [None]), *rows] or [None]
    return [asked]


def _may_wait_for_a_hosted_mac(job: dict) -> bool:
    if "uses" in job:
        # A workflow in this repo is checked in its own file.
        return not job["uses"].startswith("./")
    return not set(_labels(job)) <= KNOWN_MACHINES | KNOWN_CHOICES


def test_no_other_job_waits_for_a_hosted_apple_silicon_mac():
    waiting = {
        (path.name, name)
        for path in sorted(WORKFLOWS.glob("*.y*ml"))
        for name, job in yaml.safe_load(path.read_text(encoding="utf-8"))[
            "jobs"
        ].items()
        if _may_wait_for_a_hosted_mac(job)
    }

    assert waiting == MAY_WAIT_FOR_A_HOSTED_MAC


@pytest.mark.parametrize(
    "job",
    [
        {"runs-on": "macos-latest"},
        {"runs-on": "xcode-27"},
        {"runs-on": "a-label-nobody-has-checked"},
        {"runs-on": "${{ vars.MAC_RUNNER }}"},
        {"runs-on": "${{ inputs.fast && 'ubuntu-latest' || 'xcode-27' }}"},
        {
            "runs-on": "${{ inputs.mac && 'macos-15' || inputs.fast "
            "&& 'ubuntu-latest' || 'windows-latest' }}"
        },
        {"runs-on": {"group": "macs"}},
        {
            "runs-on": "${{ matrix.os }}",
            "strategy": {"matrix": {"include": [{"os": "xcode-27"}]}},
        },
        {
            "runs-on": "${{ matrix.os }}",
            "strategy": {"matrix": {"os": "${{ fromJSON(inputs.machines) }}"}},
        },
        {"uses": "someone/else/.github/workflows/build.yml@main"},
    ],
)
def test_the_guard_flags_every_label_it_cannot_vouch_for(job):
    assert _may_wait_for_a_hosted_mac(job)


@pytest.mark.parametrize(
    "job",
    [
        {"runs-on": "ubuntu-latest"},
        {"runs-on": "kollab-ci-macos-arm64"},
        {"runs-on": ["self-hosted", "macOS", "ARM64", "kollab-ci-macos-arm64"]},
        {"uses": "./.github/workflows/binaries.yml"},
    ],
)
def test_the_guard_accepts_our_own_mac_and_known_machines(job):
    assert not _may_wait_for_a_hosted_mac(job)
