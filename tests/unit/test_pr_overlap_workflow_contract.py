"""The overlap check must run for every open/push lifecycle event."""

from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github/workflows/pr-overlap.yml"


def test_workflow_uses_trusted_relayed_events_and_comment_scope():
    workflow = WORKFLOW.read_text()
    relay = (WORKFLOW.parent / "pr-events-relay.yml").read_text()

    # The default-branch copy wakes on the permission-less relay of pull request events (#1905).
    assert 'workflows: ["PR events relay"]' in workflow
    assert "types: [opened, synchronize, reopened, ready_for_review, edited]" in relay
    assert "issues: write" in workflow
    assert "pull-requests: write" in workflow
