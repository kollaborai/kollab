"""Regression coverage for stale-label removal (issue #1797)."""

import importlib.util
from datetime import timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / ".github" / "scripts" / "stale_pr_sweeper.py"


def _load():
    spec = importlib.util.spec_from_file_location("stale_pr_sweeper_issue_1797", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sweeper = _load()
NOW = sweeper.datetime(2026, 11, 3, 12, 0, tzinfo=sweeper.timezone.utc)


def _pr(number, *, last_commit, labels=None):
    return {
        "number": number,
        "createdAt": (NOW - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "commits": [
            {"committedDate": last_commit.strftime("%Y-%m-%dT%H:%M:%SZ")}
        ],
        "reviews": [],
        "labels": labels or [],
    }


def test_recently_active_stale_labeled_pr_is_unflagged():
    pr = _pr(
        1450,
        last_commit=NOW - timedelta(days=1),
        labels=[{"name": "status/stale"}],
    )

    assert sweeper.stale_label_action(pr, NOW, days=5) == "unflag"


def test_inactive_stale_labeled_pr_keeps_label():
    pr = _pr(
        1451,
        last_commit=NOW - timedelta(days=6),
        labels=[{"name": "status/stale"}],
    )

    assert sweeper.stale_label_action(pr, NOW, days=5) == "keep"


def test_no_stale_exemption_keeps_even_a_fresh_stale_label_untouched():
    pr = _pr(
        1452,
        last_commit=NOW - timedelta(days=1),
        labels=[{"name": "status/stale"}, {"name": "status/no-stale"}],
    )

    assert sweeper.stale_label_action(pr, NOW, days=5) == "keep"
