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


def test_ordinary_prs_with_overlapping_hunks_are_reported():
    current = _pr(
        2,
        files=[{"filename": "src/a.py", "patch": "@@ -10,3 +10,3 @@\n changed"}],
    )
    candidate = _pr(
        1,
        files=[{"filename": "src/a.py", "patch": "@@ -11,2 +11,2 @@\n other"}],
    )

    assert [match.number for match in detector.find_overlaps(current, [candidate])] == [
        1
    ]


def test_overlapping_hunks_and_multiple_shared_files_are_reported():
    current = _pr(
        2,
        files=[
            {"filename": "src/a.py", "patch": "@@ -10,3 +10,4 @@\n changed"},
            {"filename": "src/b.py", "patch": "@@ -20,2 +20,2 @@\n changed"},
        ],
    )
    overlapping_hunk = _pr(
        1,
        files=[{"filename": "src/a.py", "patch": "@@ -11,2 +11,2 @@\n other"}],
    )
    multiple_files = _pr(
        3,
        files=[
            {"filename": "src/a.py", "patch": "@@ -100,2 +100,2 @@\n other"},
            {"filename": "src/b.py", "patch": "@@ -200,2 +200,2 @@\n other"},
        ],
    )

    matches = detector.find_overlaps(current, [overlapping_hunk, multiple_files])

    assert {match.number for match in matches} == {1, 3}


def test_rename_source_overlaps_a_change_to_the_original_path():
    renamed = _pr(
        2,
        files=[
            {
                "filename": "src/new.py",
                "previous_filename": "src/old.py",
                "patch": "@@ -10,2 +10,2 @@\n changed",
            }
        ],
    )
    edited = _pr(
        1,
        files=[{"filename": "src/old.py", "patch": "@@ -11,1 +11,1 @@\n other"}],
    )

    matches = detector.find_overlaps(renamed, [edited])

    assert len(matches) == 1
    assert "src/old.py" in matches[0].reasons[0]


def test_same_file_is_reported_even_when_hunks_are_adjacent():
    current = _pr(
        2,
        files=[{"filename": "src/a.py", "patch": "@@ -10,3 +10,3 @@\n changed"}],
    )
    adjacent = _pr(
        1,
        files=[{"filename": "src/a.py", "patch": "@@ -13,0 +14 @@\n added"}],
    )

    assert [match.number for match in detector.find_overlaps(current, [adjacent])] == [1]


def test_common_base_without_a_shared_file_is_not_enough():
    current = _pr(
        2,
        files=[{"filename": "src/a.py", "patch": "@@ -10,2 +10,2 @@\n changed"}],
    )
    unrelated = _pr(
        1,
        files=[{"filename": "src/b.py", "patch": "@@ -200,2 +200,2 @@\n changed"}],
    )

    assert detector.find_overlaps(current, [unrelated]) == []


def test_comment_marker_is_stable_for_both_pr_orders():
    assert detector.overlap_marker(12, 4) == detector.overlap_marker(4, 12)
    assert detector.overlap_marker(12, 4) in detector.overlap_comment(12, 4)
    assert detector.overlap_comment(12, 4) == detector.overlap_comment(4, 12)


def test_existing_pair_comment_is_not_posted_twice(monkeypatch):
    marker = detector.overlap_marker(4, 12)
    calls = []
    monkeypatch.setattr(
        detector,
        "_gh_pages",
        lambda _path: [{"id": 7, "body": f"{marker}\nexisting notice"}],
    )
    monkeypatch.setattr(detector, "_gh_api", lambda *args, **kwargs: calls.append(args))

    detector._ensure_comment("owner/repo", 12, f"{marker}\nexisting notice", marker)

    assert calls == []


def test_changed_pair_comment_updates_the_existing_notice(monkeypatch):
    marker = detector.overlap_marker(4, 12)
    calls = []
    monkeypatch.setattr(
        detector,
        "_gh_pages",
        lambda _path: [{"id": 7, "body": f"{marker}\nold notice"}],
    )
    monkeypatch.setattr(detector, "_gh_api", lambda *args, **kwargs: calls.append((args, kwargs)))

    detector._ensure_comment("owner/repo", 12, f"{marker}\nupdated notice", marker)

    assert calls[0][0][0] == "repos/owner/repo/issues/comments/7"
    assert calls[0][1]["method"] == "PATCH"


def test_event_check_comments_on_both_prs_for_a_shared_issue(monkeypatch):
    current = _pr(12, body="Fixes #616")
    current["state"] = "open"
    candidate = _pr(4, body="Refs #616")
    candidate["state"] = "open"
    posted = []

    def pages(path):
        if path.endswith("/pulls?state=open&per_page=100"):
            return [candidate, current]
        if path.endswith("/comments?per_page=100"):
            return []
        return []

    def api(path, **kwargs):
        if path.endswith("/pulls/12"):
            return current
        posted.append((path, kwargs))
        return {}

    monkeypatch.setattr(detector, "_gh_pages", pages)
    monkeypatch.setattr(detector, "_gh_api", api)

    matches = detector.check_pull_request("owner/repo", 12)

    assert [match.number for match in matches] == [4]
    assert [path.rsplit("/", 1)[-1] for path, _ in posted] == ["comments", "comments"]
    assert {"/issues/12/" in path for path, _ in posted} == {True, False}
