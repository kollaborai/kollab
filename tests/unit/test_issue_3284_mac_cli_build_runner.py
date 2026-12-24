"""The Apple Silicon CLI build runs on the project's own Mac runner (#3284)."""

from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/binaries.yml"
SELF_HOSTED = "kollab-ci-macos-arm64"
ON_OWN_MAC = "runner.environment == 'self-hosted'"
ON_HOSTED = "runner.environment != 'self-hosted'"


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
