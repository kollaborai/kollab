import pytest

from scripts.main_red_issue import open_main_red_issue

SHA = "a" * 40
LOST = "The self-hosted runner lost communication with the server."


class Github:
    def __init__(self, jobs, attempt=1, annotations=None):
        self.jobs = jobs
        self.attempt = attempt
        self.annotations = annotations if annotations is not None else {12: [{"message": LOST}]}
        self.posts = []
        self.issues = []

    def __call__(self, args):
        path = args[1]
        if path == "repos/o/r/actions/runs/7":
            return {"head_sha": SHA, "html_url": "https://example.test/run/7", "run_attempt": self.attempt}
        if path == "repos/o/r/actions/runs/7/jobs?per_page=100":
            return {"jobs": self.jobs}
        if path.startswith("repos/o/r/check-runs/") and "/annotations" in path:
            return self.annotations.get(int(path.split("/")[4]), [])
        if path == "repos/o/r/actions/runs/7/rerun-failed-jobs":
            self.posts.append(path)
            return ""
        if path == f"repos/o/r/commits/{SHA}/pulls?per_page=100":
            return []
        if path == "repos/o/r/issues?state=all&per_page=100":
            return self.issues
        if path == "repos/o/r/issues" and "POST" in args:
            fields = dict(args[i + 1].split("=", 1) for i, v in enumerate(args[:-1]) if v == "-f")
            issue = {"number": 1, "html_url": "https://example.test/issue/1", **fields}
            self.issues.append(issue)
            return issue
        raise AssertionError(args)


def lost_job(**changes):
    return {"id": 12, "name": "ci/agent-shell-sandbox-macos", "conclusion": "failure",
            "steps": [{"name": "Run tests", "conclusion": "success"}], **changes}


def test_lost_runner_retries_without_opening_issue():
    gh = Github([lost_job(), {"name": "ci/tests", "conclusion": "failure"}])
    open_main_red_issue("o/r", "7", gh=gh)
    assert gh.posts == ["repos/o/r/actions/runs/7/rerun-failed-jobs"]
    assert not gh.issues


def test_lost_runner_on_second_attempt_reports_loss_without_revert():
    gh = Github([lost_job()], attempt=2)
    open_main_red_issue("o/r", "7", gh=gh)
    assert not gh.posts
    assert "lost communication" in gh.issues[0]["body"].lower()
    assert "git revert" not in gh.issues[0]["body"]


@pytest.mark.parametrize("jobs,annotations", [
    ([lost_job(steps=[{"conclusion": "failure"}])], {12: [{"message": LOST}]}),
    ([lost_job()], {12: []}),
    ([lost_job(), lost_job(id=13, name="other", steps=[{"conclusion": "failure"}])], {12: [{"message": LOST}]}),
    ([{"name": "ci/tests", "conclusion": "failure"}], {}),
    ([lost_job(steps=None)], {12: [{"message": LOST}]}),
])
def test_missing_evidence_or_real_failure_keeps_revert(jobs, annotations):
    gh = Github(jobs, annotations=annotations)
    open_main_red_issue("o/r", "7", gh=gh)
    assert not gh.posts
    assert f"git revert -m 1 {SHA}" in gh.issues[0]["body"]
