"""Manual DoD runs must use trusted repository code, even when dispatched on a PR ref."""

from __future__ import annotations

from pathlib import Path

import yaml

WORKFLOW_FILE = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "pr-gates-dod.yml"


def test_manual_dispatch_checks_out_the_default_branch() -> None:
    workflow = yaml.load(WORKFLOW_FILE.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    steps = workflow["jobs"]["dod"]["steps"]
    checkout = next(s for s in steps if s.get("uses", "").startswith("actions/checkout@"))

    assert checkout["with"]["ref"] == (
        "${{ github.event_name == 'workflow_dispatch' && github.event.repository.default_branch || github.sha }}"
    )
