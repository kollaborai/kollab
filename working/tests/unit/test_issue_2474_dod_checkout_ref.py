"""The DoD workflow runs the script from the commit its workflow file came from (#2474).

GitHub loads a pull_request_target workflow from the base branch tip (github.sha).
Checking out the PR's recorded base.sha instead paired a new workflow with an old
script, which rejected --event-name on every PR behind main.
"""

from __future__ import annotations

from pathlib import Path

import yaml

WORKFLOW_FILE = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "pr-gates-dod.yml"


def _checkout_ref() -> str:
    workflow = yaml.load(WORKFLOW_FILE.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    steps = workflow["jobs"]["dod"]["steps"]
    checkout = next(s for s in steps if s.get("uses", "").startswith("actions/checkout@"))
    return checkout["with"]["ref"]


def test_dod_checks_out_the_commit_the_workflow_came_from() -> None:
    assert _checkout_ref() == (
        "${{ github.event_name == 'workflow_dispatch' && github.event.repository.default_branch || github.sha }}"
    )


def test_dod_never_checks_out_the_recorded_base_or_pr_code() -> None:
    ref = _checkout_ref()
    for stale_or_untrusted in ("pull_request.base.sha", "pull_request.head", "merge"):
        assert stale_or_untrusted not in ref
