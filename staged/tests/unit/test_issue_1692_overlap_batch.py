"""Merge-flow batch PRs land other PRs and must not be reported as overlaps (#1692)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT_PATH = (
    Path(__file__).resolve().parents[2] / ".github" / "scripts" / "pr_overlap_detector.py"
)
SPEC = importlib.util.spec_from_file_location("pr_overlap_detector_1692", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
detector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(detector)

PATCH = [{"filename": "src/a.py", "patch": "@@ -10,3 +10,3 @@\n changed"}]


def _pr(number: int, head: str) -> dict:
    return {
        "number": number,
        "title": "",
        "body": "Refs #1",
        "head": {"ref": head},
        "base": {"ref": "main"},
        "files": PATCH,
    }


def test_merge_flow_batch_pr_is_not_reported_in_either_direction():
    source = _pr(1, "fix/issue-1")
    batch = _pr(2, "merge-flow/batch-20261130-175942")

    assert detector.find_overlaps(batch, [source]) == []
    assert detector.find_overlaps(source, [batch]) == []


def test_ordinary_prs_sharing_a_hunk_are_still_reported():
    current = _pr(2, "fix/issue-2")
    candidate = _pr(1, "fix/issue-1")

    assert [match.number for match in detector.find_overlaps(current, [candidate])] == [1]
