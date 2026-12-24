"""Privileged manual workflows must check out protected source."""

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
TRUSTED_DISPATCH_REF = (
    "${{ github.event_name == 'workflow_dispatch' "
    "&& github.event.repository.default_branch || github.sha }}"
)


@pytest.mark.parametrize(
    "workflow_path",
    [
        REPO_ROOT / ".github" / "workflows" / "pr-gates-dod.yml",
        REPO_ROOT / ".github" / "workflows" / "stale-pr-sweeper.yml",
    ],
)
def test_privileged_manual_dispatch_checks_out_default_branch(workflow_path: Path) -> None:
    workflow = yaml.load(workflow_path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    checkout = next(
        step
        for step in workflow["jobs"][next(iter(workflow["jobs"]))]["steps"]
        if step.get("uses", "").startswith("actions/checkout@")
    )

    assert checkout["with"]["ref"] == TRUSTED_DISPATCH_REF
