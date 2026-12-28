from __future__ import annotations

import json

from scripts import flake_catcher as catcher


class FakeGitHub:
    def __init__(self, logs: str) -> None:
        self.logs = logs
        self.created: list[dict[str, str]] = []

    def __call__(self, args: list[str]) -> str:
        path = args[1]
        if path == "repos/owner/repo/actions/runs/7":
            return json.dumps({"html_url": "https://example.test/runs/7", "conclusion": "success", "run_attempt": 2})
        if path == "repos/owner/repo/actions/runs/7/attempts/1/jobs?per_page=100":
            return json.dumps({"jobs": [{"id": 90, "conclusion": "failure"}]})
        if path == "repos/owner/repo/actions/jobs/90/logs":
            return self.logs
        if path == "repos/owner/repo/issues?state=all&per_page=100":
            return "[]"
        if path == "repos/owner/repo/issues" and "--method" in args:
            fields = dict(args[i + 1].split("=", 1) for i, value in enumerate(args[:-1]) if value == "-f")
            self.created.append(fields)
            return json.dumps({"number": len(self.created), **fields})
        raise AssertionError(args)


def test_browser_runner_self_tests_do_not_create_issues() -> None:
    logs = "\n".join(
        [f"FAIL {name} (1.0s) /tmp/runner-test/{name}" for name in
         ("bad", "stalled", "resistant", "times-out", "issue-2008", "issue-2008-timeout")]
        + ["2026-12-26T12:00:00.123Z FAIL chat-file-links (124.1s) /runner/temp/kollab-browser-results/chat-file-links"]
    )
    gh = FakeGitHub(logs)
    catcher.open_or_update_flaky_tests("owner/repo", "7", 2, gh=gh)
    assert [issue["title"] for issue in gh.created] == ["flaky test: chat-file-links"]


def test_vitest_failures_are_recorded_and_deduplicated() -> None:
    line = "2026-12-26T12:00:00.123Z  FAIL  tests/chat.test.ts > chat > opens café"
    gh = FakeGitHub("\n".join([line, line, "PASS  tests/chat.test.ts > chat > works"]))
    catcher.open_or_update_flaky_tests("owner/repo", "7", 2, gh=gh)
    assert [issue["title"] for issue in gh.created] == ["flaky test: tests/chat.test.ts > chat > opens café"]


def test_empty_and_unrelated_failures_do_not_create_issues() -> None:
    gh = FakeGitHub("FAIL bad (1.0s) /tmp/kollab-browser-results-fake/bad\nFAIL other (1.0s) /tmp/other\n")
    assert catcher.open_or_update_flaky_tests("owner/repo", "7", 2, gh=gh) == []
    assert catcher.parse_failed_lines("") == []
