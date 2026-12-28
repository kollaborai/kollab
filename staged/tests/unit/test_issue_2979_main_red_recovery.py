"""A green main run resolves only incidents covered by that commit."""

from pathlib import Path

import pytest
import yaml

from scripts import main_red_issue

GREEN = "a" * 40
OLDER = "b" * 40
OTHER = "c" * 40
URL = "https://github.com/owner/repo/actions/runs/7"


class FakeGh:
    def __init__(self, issues):
        self.issues = issues
        self.calls = []

    def __call__(self, args):
        self.calls.append(args)
        path = args[1]
        if path == "repos/owner/repo/actions/runs/7":
            return {"head_sha": GREEN, "html_url": URL, "conclusion": "success",
                    "head_branch": "main", "event": "push", "status": "completed"}
        if path == "repos/owner/repo/issues?state=open&per_page=100":
            return [self.issues]
        if path == f"repos/owner/repo/compare/{OLDER}...{GREEN}":
            return {"status": "ahead"}
        if path == f"repos/owner/repo/compare/{OTHER}...{GREEN}":
            return {"status": "diverged"}
        if path.endswith("/comments"):
            return {}
        if "--method" in args and args[args.index("--method") + 1] == "PATCH":
            number = int(path.rsplit("/", 1)[1])
            next(issue for issue in self.issues if issue["number"] == number)["state"] = "closed"
            return {}
        raise AssertionError(args)


def issue(number, body, **extra):
    return {"number": number, "state": "open", "body": body, **extra}


def test_green_run_closes_only_covered_marked_issues(monkeypatch):
    gh = FakeGh([
        issue(1, f"<!-- main-red:{OLDER} -->"),
        issue(2, f"<!-- main-red:{GREEN} -->"),
        issue(3, f"<!-- main-red:{OTHER} -->"),
        issue(4, "ordinary issue"),
        issue(5, f"<!-- main-red:{GREEN} -->", pull_request={}),
    ])
    monkeypatch.setattr(main_red_issue, "_run_gh", gh)
    assert main_red_issue.main(["--repo", "owner/repo", "--run-id", "7", "--close"]) == 0
    assert [i["state"] for i in gh.issues] == ["closed", "closed", "open", "open", "open"]
    comments = [c for c in gh.calls if c[1].endswith("/comments")]
    assert len(comments) == 2
    assert all(any(URL in arg for arg in call) for call in comments)


def test_green_run_without_issues_is_noop(monkeypatch):
    gh = FakeGh([])
    monkeypatch.setattr(main_red_issue, "_run_gh", gh)
    main_red_issue.main(["--repo", "owner/repo", "--run-id", "7", "--close"])
    assert not any("--method" in call for call in gh.calls)


def test_rejects_non_green_run(monkeypatch):
    gh = FakeGh([])
    def failed(args):
        result = gh(args)
        if args[1].endswith("/actions/runs/7"):
            result["conclusion"] = "failure"
        return result
    monkeypatch.setattr(main_red_issue, "_run_gh", failed)
    with pytest.raises(ValueError):
        main_red_issue.main(["--repo", "owner/repo", "--run-id", "7", "--close"])
    assert len(gh.calls) == 1


def test_success_workflow_filters_and_permissions():
    path = Path(__file__).resolve().parents[2] / ".github/workflows/main-red.yml"
    job = yaml.safe_load(path.read_text())["jobs"]["close-issues"]
    for part in ("conclusion == 'success'", "head_branch == 'main'", "'push'", "'workflow_dispatch'"):
        assert part in job["if"]
    assert job["permissions"] == {"contents": "read", "issues": "write", "actions": "read"}
    assert any("--close" in step.get("run", "") for step in job["steps"])
