from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


def _pull_request_workflows():
    for path in sorted(WORKFLOWS.glob("*.yml")):
        workflow = yaml.safe_load(path.read_text()) or {}
        triggers = workflow.get("on", workflow.get(True, {})) or {}
        if isinstance(triggers, dict) and any(
            event in triggers
            for event in ("pull_request", "pull_request_target", "pull_request_review")
        ):
            yield path, workflow


def test_pull_request_check_jobs_have_bounded_timeouts() -> None:
    missing = []
    for path, workflow in _pull_request_workflows():
        for job_id, job in (workflow.get("jobs") or {}).items():
            timeout = job.get("timeout-minutes")
            if not isinstance(timeout, int) or not 1 <= timeout <= 360:
                missing.append(f"{path.relative_to(ROOT)}:{job_id}")

    assert not missing, "PR check jobs need a bounded timeout: " + ", ".join(missing)


def test_ci_unit_test_shards_have_fifteen_minute_timeout() -> None:
    workflow = yaml.safe_load((WORKFLOWS / "ci.yml").read_text()) or {}
    assert workflow["jobs"]["tests"]["timeout-minutes"] == 15
