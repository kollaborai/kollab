"""Regression tests for linked-issue validation on PRs (#1790)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "pr_gates_dod.py"
spec = importlib.util.spec_from_file_location("pr_gates_dod_issue_1790", SCRIPT)
pr_gates_dod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pr_gates_dod
spec.loader.exec_module(pr_gates_dod)


def _pr_data(body: str) -> pr_gates_dod.PRData:
    data = pr_gates_dod.PRData(
        title="fix(ci): linked issue validation",
        body=body,
        commits=(),
        changed_files=(),
        unresolved_threads=0,
        review_comment_bodies=(),
        default_branch="main",
        default_branch_head="a" * 40,
        merge_base_sha="a" * 40,
        commits_behind_base=0,
    )
    object.__setattr__(data, "pull_number", 1529)
    return data


def test_linked_issue_must_not_be_the_pull_request_number():
    config = pr_gates_dod.DodConfig(enabled=True, checks=["linked_issue"])

    self_reference = pr_gates_dod.evaluate(config, _pr_data("Refs #1529"))
    distinct_issue = pr_gates_dod.evaluate(config, _pr_data("Refs #1530"))

    assert self_reference.failed == [
        ("linked_issue", "body must reference an issue other than PR #1529")
    ]
    assert distinct_issue.failed == []
