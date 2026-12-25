"""Regression coverage for CI automation defects in issue #2320."""

from __future__ import annotations

import importlib.util
from datetime import datetime, timezone
from pathlib import Path

from scripts.main_red_issue import open_main_red_issue

ROOT = Path(__file__).resolve().parents[2]


def _load_script(name: str):
    path = ROOT / ".github" / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stale_sweeper = _load_script("stale_pr_sweeper")
overlap_detector = _load_script("pr_overlap_detector")
RUN_SHA = "a" * 40


class MainRedGh:
    def __init__(self, issue: dict):
        self.issue = issue
        self.patches: list[tuple[str, dict]] = []

    def __call__(self, args):
        path = args[1]
        if path == "repos/owner/repo/actions/runs/7":
            return {"head_sha": RUN_SHA, "html_url": "https://example.test/runs/current"}
        if path == "repos/owner/repo/actions/runs/7/jobs?per_page=100":
            return {"jobs": [{"name": "Current failing job", "conclusion": "failure"}]}
        if path == f"repos/owner/repo/commits/{RUN_SHA}/pulls?per_page=100":
            return []
        if path == "repos/owner/repo/issues?state=all&per_page=100":
            return [self.issue]
        if path == f"repos/owner/repo/issues/{self.issue['number']}":
            fields = {
                args[i + 1].split("=", 1)[0]: args[i + 1].split("=", 1)[1]
                for i, value in enumerate(args[:-1])
                if value == "-f"
            }
            self.patches.append((args[args.index("--method") + 1], fields))
            self.issue.update(fields)
            return self.issue
        if path.endswith("/comments?per_page=100"):
            return []
        raise AssertionError(f"unexpected API call: {args}")


def _main_red_issue(*, state: str = "open", body: str | None = None) -> dict:
    return {
        "number": 42,
        "state": state,
        "body": body if body is not None else f"<!-- main-red:{RUN_SHA} -->\nold details",
        "html_url": "https://example.test/issues/42",
    }


def test_closed_main_red_issue_is_reopened():
    gh = MainRedGh(_main_red_issue(state="closed"))

    open_main_red_issue("owner/repo", "7", gh=gh)

    assert any(method == "PATCH" and fields.get("state") == "open" for method, fields in gh.patches)


def test_existing_main_red_issue_refreshes_run_and_failed_jobs():
    gh = MainRedGh(_main_red_issue())

    open_main_red_issue("owner/repo", "7", gh=gh)

    patched_bodies = [fields["body"] for _, fields in gh.patches if "body" in fields]
    assert patched_bodies
    assert "https://example.test/runs/current" in patched_bodies[0]
    assert "Current failing job" in patched_bodies[0]


def test_no_stale_opt_out_removes_existing_stale_label():
    pr = {
        "labels": [
            {"name": "status/no-stale"},
            {"name": "status/stale"},
        ]
    }

    action = stale_sweeper.stale_label_action(pr, datetime.now(timezone.utc))

    assert action == "unflag"


def test_shared_file_is_not_reported_when_hunks_do_not_overlap():
    current = {
        "number": 1,
        "state": "open",
        "head": {"ref": "branch-one"},
        "base": {"ref": "main"},
        "_merge_base": "shared-base",
        "files": [{"filename": "src/shared.py", "patch": "@@ -10,2 +10,2 @@\n-old\n+new"}],
    }
    candidate = {
        "number": 2,
        "state": "open",
        "head": {"ref": "branch-two"},
        "base": {"ref": "main"},
        "_merge_base": "shared-base",
        "files": [{"filename": "src/shared.py", "patch": "@@ -200,2 +200,2 @@\n-old\n+new"}],
    }

    matches = overlap_detector.find_overlaps(current, [candidate])

    assert matches == []
