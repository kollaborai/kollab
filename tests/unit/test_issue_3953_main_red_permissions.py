from pathlib import Path

import yaml


def test_main_red_issue_job_can_write_pull_request_comments():
    workflow = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / ".github/workflows/main-red.yml").read_text()
    )
    job = workflow["jobs"]["open-issue"]
    assert any("scripts/main_red_issue.py" in step.get("run", "") for step in job["steps"])
    assert job["permissions"]["pull-requests"] == "write"
