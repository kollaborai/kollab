"""A pr-chain progress note starts no definition-of-done job (#3762)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

WORKFLOW_FILE = (
    Path(__file__).resolve().parents[2] / ".github" / "workflows" / "pr-gates-dod.yml"
)
NOTE = "worker heartbeat 7 on pr #1\n<!-- pr-chain-event:7e1ffdad -->"


def _job_runs(
    event_name: str, *, on_pull_request: bool = True, author: str = "", body: str = ""
) -> bool:
    """Evaluate the job's own `if` for one event. It uses only &&, ||, !, ==, != and contains()."""
    condition = yaml.load(
        WORKFLOW_FILE.read_text(encoding="utf-8"), Loader=yaml.BaseLoader
    )["jobs"]["dod"]["if"]
    values = {
        "github.event_name": event_name,
        "github.event.issue.pull_request": {} if on_pull_request else None,
        "github.event.comment.user.login": author,
        "github.event.comment.body": body,
    }
    python = (
        condition.replace("&&", " and ").replace("||", " or ").replace("null", "None")
    )
    python = python.replace("!(", " not (")
    python = re.sub(r"fromJSON\('(\[[^']*\])'\)", r"\1", python)
    for name in sorted(values, key=len, reverse=True):
        python = python.replace(name, f"values[{name!r}]")
    assert "github." not in re.sub(
        r"values\['[^']*'\]", "", python
    ), f"unknown value in: {condition}"
    contains = lambda box, item: item in box  # noqa: E731
    return bool(
        eval(
            " ".join(python.split()),
            {"__builtins__": {}},
            {"values": values, "contains": contains},
        )
    )


@pytest.mark.parametrize("author", ["maarco", "kollaborai"])
def test_a_progress_note_starts_no_job(author: str) -> None:
    assert not _job_runs("issue_comment", author=author, body=NOTE)


@pytest.mark.parametrize(
    ("author", "body"),
    [
        ("maarco", "<!-- pr-chain:verdict -->\nIndependent review: FAIL"),
        ("kollaborai", "F1 is still open"),
        ("maarco", "Recheck DoD."),
        ("someone-else", NOTE),
    ],
)
def test_every_other_comment_still_starts_the_check(author: str, body: str) -> None:
    assert _job_runs("issue_comment", author=author, body=body)


def test_a_comment_on_an_ordinary_issue_starts_no_job() -> None:
    assert not _job_runs(
        "issue_comment", on_pull_request=False, author="maarco", body="Recheck DoD."
    )


@pytest.mark.parametrize("event_name", ["pull_request_target", "workflow_dispatch"])
def test_the_other_events_always_start_the_check(event_name: str) -> None:
    assert _job_runs(event_name, on_pull_request=False)
