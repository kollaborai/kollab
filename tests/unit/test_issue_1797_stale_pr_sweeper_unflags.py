"""Regression coverage for stale-label removal (issue #1797)."""

import importlib.util
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / ".github" / "scripts" / "stale_pr_sweeper.py"


def _load():
    spec = importlib.util.spec_from_file_location("stale_pr_sweeper_issue_1797", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sweeper = _load()
NOW = datetime(2026, 11, 3, 12, 0, tzinfo=timezone.utc)


def _pr(number, *, last_commit, labels=None):
    return {
        "number": number,
        "createdAt": (NOW - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "commits": [
            {"committedDate": last_commit.strftime("%Y-%m-%dT%H:%M:%SZ")}
        ],
        "reviews": [],
        "labels": labels or [],
        "title": f"PR {number}",
        "isDraft": False,
        "body": None,
        "headRefOid": f"head-{number}",
        "mergeStateStatus": "CLEAN",
        "mergeable": "MERGEABLE",
        "statusCheckRollup": [],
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



def test_live_sweep_removes_recent_label_and_lists_removal(monkeypatch, tmp_path, capsys):
    recent = _pr(
        1450,
        last_commit=NOW - timedelta(days=1),
        labels=[{"name": "status/stale"}],
    )
    inactive = _pr(
        1451,
        last_commit=NOW - timedelta(days=6),
        labels=[{"name": "status/stale"}],
    )
    exempt = _pr(
        1452,
        last_commit=NOW - timedelta(days=1),
        labels=[{"name": "status/stale"}, {"name": "status/no-stale"}],
    )

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(sweeper, "datetime", FrozenDateTime)
    monkeypatch.setattr(sweeper, "fetch_open_prs", lambda repo: [recent, inactive, exempt])
    monkeypatch.setattr(sweeper, "fetch_compare", lambda repo, head: {"behind_by": 0})
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(sweeper.subprocess, "run", fake_run)
    digest_path = tmp_path / "digest.md"

    assert sweeper.main(["--repo", "owner/repo", "--digest", str(digest_path)]) == 0

    assert len(calls) == 1
    assert calls[0][0:3] == ["gh", "pr", "edit"]
    assert "1450" in calls[0]
    assert "--remove-label" in calls[0]
    digest = digest_path.read_text(encoding="utf-8")
    assert "## Stale labels removed" in digest
    assert "#1450" in digest
    assert "#1451" not in digest.split("## Stale labels removed", 1)[1]
    assert "flag summary" in capsys.readouterr().out


def test_dry_run_lists_pending_removal_without_changing_labels(
    monkeypatch, tmp_path
):
    recent = _pr(
        1453,
        last_commit=NOW - timedelta(days=1),
        labels=[{"name": "status/stale"}],
    )

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(sweeper, "datetime", FrozenDateTime)
    monkeypatch.setattr(sweeper, "fetch_open_prs", lambda repo: [recent])
    monkeypatch.setattr(sweeper, "fetch_compare", lambda repo, head: {"behind_by": 0})

    def fail_if_called(*args, **kwargs):
        raise AssertionError("dry run must not change labels")

    monkeypatch.setattr(sweeper.subprocess, "run", fail_if_called)
    digest_path = tmp_path / "dry-run-digest.md"

    assert sweeper.main(
        ["--repo", "owner/repo", "--dry-run", "--digest", str(digest_path)]
    ) == 0

    digest = digest_path.read_text(encoding="utf-8")
    assert "## Stale labels to remove (dry run)" in digest
    assert "#1453: would remove status/stale" in digest
