"""Prevent noisy overlap alerts and consolidate notices per newer PR."""

import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "pr_overlap_noise",
    Path(__file__).resolve().parents[2] / ".github/scripts/pr_overlap_detector.py",
)
assert SPEC and SPEC.loader
detector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(detector)


def pull(number, filename="src/a.py", patch="@@ -10,2 +10,2 @@\n-old\n+new\n context"):
    return {
        "number": number,
        "state": "open",
        "head": {"ref": f"work/{number}", "sha": f"head{number}"},
        "base": {"ref": "main", "sha": "base"},
        "_merge_base": "base",
        "files": [{"filename": filename, "patch": patch}],
    }


def test_disjoint_edits_and_generated_files_do_not_alert():
    first = pull(1)
    second = pull(2, patch="@@ -80,2 +80,2 @@\n-old\n+new\n context")
    assert detector.find_overlaps(first, [second]) == []
    assert detector.find_overlaps(pull(1, "uv.lock"), [pull(2, "uv.lock")]) == []


def test_context_and_different_merge_bases_do_not_alert():
    first = pull(1, patch="@@ -10,3 +10,3 @@\n-old\n+new\n context\n context")
    second = pull(2, patch="@@ -10,3 +10,3 @@\n context\n-old\n+new\n context")
    assert detector.find_overlaps(first, [second]) == []
    second["files"] = first["files"]
    second["_merge_base"] = "another-base"
    assert detector.find_overlaps(first, [second]) == []


def test_same_changed_lines_and_shared_issue_still_alert():
    assert [m.number for m in detector.find_overlaps(pull(1), [pull(2)])] == [2]
    first, second = pull(1, "uv.lock"), pull(2, "uv.lock")
    first["body"], second["body"] = "Fixes #42", "Refs #42"
    assert [m.number for m in detector.find_overlaps(first, [second])] == [2]


def test_summary_is_owned_by_newer_pr_and_is_updated_once(monkeypatch):
    pulls = [pull(1), pull(2), pull(3)]
    for item in pulls:
        item.pop("_merge_base")
    comments = {1: [], 2: [], 3: []}
    writes = []
    comparisons = []

    def pages(path):
        if "/pulls?" in path:
            return pulls
        if "/files?" in path:
            return pulls[int(path.split("/pulls/")[1].split("/")[0]) - 1]["files"]
        if "/comments?" in path:
            return comments[int(path.split("/issues/")[1].split("/")[0])]
        raise AssertionError(path)

    def api(path, **kwargs):
        if "/compare/" in path:
            comparisons.append(path)
            return {"merge_base_commit": {"sha": "base"}}
        writes.append((path, kwargs))
        return {}

    monkeypatch.setattr(detector, "_gh_pages", pages)
    monkeypatch.setattr(detector, "_gh_api", api)
    detector.check_pull_request("owner/repo", 3)
    assert len(comparisons) == 3
    assert len(writes) == 2
    assert all(kwargs["method"] == "POST" for _, kwargs in writes)
    assert {path for path, _ in writes} == {
        "repos/owner/repo/issues/2/comments",
        "repos/owner/repo/issues/3/comments",
    }
    import json

    body = json.loads(writes[-1][1]["body"])["body"]
    assert "#1" in body and "#2" in body


def test_summary_updates_in_place_and_clears_when_overlap_closes(monkeypatch):
    import json

    comments = [
        {
            "id": 7,
            "user": {"login": "github-actions[bot]"},
            "body": detector._summary_comment(
                [detector.OverlapMatch(1, ["shared issue"])]
            ),
        }
    ]
    writes = []
    monkeypatch.setattr(detector, "_gh_pages", lambda _: comments)

    def api(path, **kwargs):
        writes.append((path, kwargs))
        comments[0]["body"] = json.loads(kwargs["body"])["body"]

    monkeypatch.setattr(detector, "_gh_api", api)
    detector._sync_summary(
        "owner/repo", 2, [detector.OverlapMatch(1, ["shared issue"])]
    )
    assert writes == []
    detector._sync_summary("owner/repo", 2, [])
    assert len(writes) == 1
    assert writes[0][0].endswith("/issues/comments/7")
    assert writes[0][1]["method"] == "PATCH"
    assert "no current overlaps" in comments[0]["body"]
    detector._sync_summary("owner/repo", 2, [])
    assert len(writes) == 1


def test_existing_legacy_notice_does_not_trigger_a_second_post(monkeypatch):
    comments = [
        {
            "id": 1,
            "user": {"login": "github-actions[bot]"},
            "body": "<!-- kollab-pr-overlap:1:2 --> old notice",
        },
    ]
    writes = []
    monkeypatch.setattr(detector, "_gh_pages", lambda _: comments)
    monkeypatch.setattr(
        detector, "_gh_api", lambda *args, **kwargs: writes.append(args)
    )
    detector._sync_summary(
        "owner/repo", 2, [detector.OverlapMatch(1, ["shared issue"])]
    )
    assert writes == []


def test_unowned_markers_do_not_allow_editing_a_human_comment(monkeypatch):
    comments = [
        {"id": 9, "user": {"login": "someone"}, "body": detector._SUMMARY_MARKER},
    ]
    writes = []
    monkeypatch.setattr(detector, "_gh_pages", lambda _: comments)
    monkeypatch.setattr(
        detector, "_gh_api", lambda *args, **kwargs: writes.append((args, kwargs))
    )
    detector._sync_summary(
        "owner/repo", 2, [detector.OverlapMatch(1, ["shared issue"])]
    )
    assert len(writes) == 1
    assert writes[0][1]["method"] == "POST"


def test_insertions_and_replacements_use_base_coordinates():
    assert detector._line_overlap("@@ -10,0 +11 @@\n+one", "@@ -10,0 +11 @@\n+two")
    assert not detector._line_overlap(
        "@@ -10,1 +10,1 @@\n-old\n+new",
        "@@ -11,1 +11,1 @@\n-old\n+new",
    )
    assert not detector._line_overlap(None, "@@ -10,1 +10,1 @@\n-old\n+new")


def test_api_failure_explains_next_step(monkeypatch, capsys):
    def fail(*_args):
        raise RuntimeError("GitHub unavailable")

    monkeypatch.setenv("GH_REPO", "owner/repo")
    monkeypatch.setenv("PR_NUMBER", "2")
    monkeypatch.setattr(detector, "check_pull_request", fail)
    assert detector.main() == 1
    message = capsys.readouterr().err
    assert "GitHub unavailable" in message
    assert "rerun" in message.lower()
