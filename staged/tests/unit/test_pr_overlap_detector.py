"""Regression coverage for automatic duplicate-intent PR detection."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT_PATH = (
    Path(__file__).resolve().parents[2]
    / ".github"
    / "scripts"
    / "pr_overlap_detector.py"
)
SPEC = importlib.util.spec_from_file_location("pr_overlap_detector", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
detector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(detector)


def _pr(number: int, *, title: str = "", body: str = "", head: str | None = None, base: str = "main", files=None):
    return {
        "number": number,
        "title": title,
        "body": body,
        "head": {"ref": head or f"work/{number}"},
        "base": {"ref": base},
        "files": files or [],
    }


def test_same_linked_issue_is_reported_from_title_or_body():
    current = _pr(2, body="Refs #616")
    candidate = _pr(1, title="Fixes #616")

    matches = detector.find_overlaps(current, [candidate])

    assert len(matches) == 1
    assert "issue #616" in matches[0].reasons[0].lower()


def test_same_head_branch_and_stacked_branches_are_reported():
    current = _pr(2, head="feature")
    same_head = _pr(1, head="feature")
    stacked = _pr(3, head="other", base="feature")

    matches = detector.find_overlaps(current, [same_head, stacked])

    assert {match.number for match in matches} == {1, 3}
    assert all("branch" in " ".join(match.reasons).lower() for match in matches)


def test_same_branch_name_from_different_forks_is_not_a_branch_overlap():
    current = _pr(2, head="feature")
    current["head"]["repo"] = {"full_name": "owner-one/repo"}
    candidate = _pr(1, head="feature")
    candidate["head"]["repo"] = {"full_name": "owner-two/repo"}

    assert detector.find_overlaps(current, [candidate]) == []


def test_merge_flow_window_and_source_pr_are_not_reported_as_overlapping():
    source = _pr(
        1,
        files=[{"filename": "src/a.py", "patch": "@@ -10,3 +10,3 @@\n changed"}],
    )
    window = _pr(
        2,
        head="merge-flow/window-abc",
        files=[{"filename": "src/a.py", "patch": "@@ -10,3 +10,3 @@\n changed"}],
    )
    another_window = _pr(
        3,
        head="merge-flow/window-def",
        files=[{"filename": "src/a.py", "patch": "@@ -10,3 +10,3 @@\n merged"}],
    )

    assert detector.find_overlaps(window, [source, another_window]) == []
    assert detector.find_overlaps(source, [window]) == []
    assert detector.find_overlaps(another_window, [window]) == []


def test_file_changes_need_a_shared_merge_base_and_changed_lines():
    current = _pr(2, files=[{"filename": "src/a.py", "patch": "@@ -10,2 +10,2 @@\n-old\n+new"}])
    candidate = _pr(1, files=[{"filename": "src/a.py", "patch": "@@ -10,2 +10,2 @@\n-old\n+other"}])
    assert detector.find_overlaps(current, [candidate]) == []
    current["_merge_base"] = candidate["_merge_base"] = "base"
    assert [match.number for match in detector.find_overlaps(current, [candidate])] == [1]
    candidate["files"][0]["patch"] = "@@ -13,0 +14 @@\n+added"
    assert detector.find_overlaps(current, [candidate]) == []


def test_rename_source_overlaps_a_change_to_the_original_path():
    renamed = _pr(2, files=[{
        "filename": "src/new.py", "previous_filename": "src/old.py",
        "patch": "@@ -10,2 +10,2 @@\n-old\n+new",
    }])
    edited = _pr(1, files=[{
        "filename": "src/old.py", "patch": "@@ -10,1 +10,1 @@\n-old\n+other",
    }])
    renamed["_merge_base"] = edited["_merge_base"] = "base"
    matches = detector.find_overlaps(renamed, [edited])
    assert len(matches) == 1
    assert "src/old.py" in matches[0].reasons[0]


def test_common_base_without_a_shared_change_is_not_enough():
    current = _pr(2, files=[{"filename": "src/a.py"}])
    candidate = _pr(1, files=[{"filename": "src/b.py"}])
    assert detector.find_overlaps(current, [candidate]) == []
