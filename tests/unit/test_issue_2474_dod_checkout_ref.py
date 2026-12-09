"""Regression coverage for the trusted DoD workflow checkout ref."""

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_FILE = REPO_ROOT / ".github" / "workflows" / "pr-gates-dod.yml"


def test_dod_workflow_checks_out_a_trusted_ref() -> None:
    workflow = yaml.load(WORKFLOW_FILE.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    checkout = next(
        step
        for step in workflow["jobs"]["dod"]["steps"]
        if step.get("uses", "").startswith("actions/checkout@")
    )

    assert checkout["with"]["ref"] == (
        "${{ github.event_name == 'workflow_dispatch' "
        "&& github.event.repository.default_branch || github.sha }}"
    )
