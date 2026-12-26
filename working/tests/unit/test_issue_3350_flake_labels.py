"""An issue for a flaky test carries the labels that put it in the build queue (#3350)."""

import json
from pathlib import Path

import pytest

from scripts import flake_catcher as catcher

ROOT = Path(__file__).resolve().parents[2]
TEST = "tests/unit/test_alpha.py::test_one"


class Gh:
    """One CI run whose first attempt failed TEST. `calls` holds every write."""

    def __init__(self, issues):
        self.issues = issues
        self.calls = []

    def __call__(self, args):
        path = args[1].removeprefix("repos/owner/repo/")
        if "--method" in args:
            sent = [args[i + 1].split("=", 1) for i, arg in enumerate(args) if arg == "-f"]
            self.calls.append((args[args.index("--method") + 1], path, sent))
            return json.dumps({"number": 12, "title": catcher.build_issue_title(TEST), "state": "open", "body": ""})
        if path == "actions/runs/7":
            return json.dumps({"html_url": "https://example.test/runs/7", "conclusion": "success", "run_attempt": 2})
        if path.startswith("actions/runs/7/attempts/1/jobs"):
            return json.dumps({"jobs": [{"id": 90, "conclusion": "failure"}]})
        if path == "actions/jobs/90/logs":
            line = f"FAILED {TEST} - AssertionError"
            return f"=========== short test summary info ============\n{line}\n==== 1 failed in 0.10s ===="
        return json.dumps(self.issues if path.startswith("issues?") else [])

    def labels(self, method, path):
        sent = [pair for m, p, pairs in self.calls if (m, p) == (method, path) for pair in pairs]
        return [value for key, value in sent if key == "labels[]"]


def test_a_new_issue_can_be_built():
    gh = Gh([])
    catcher.open_or_update_flaky_tests("owner/repo", "7", 2, gh=gh)
    assert gh.labels("POST", "issues") == ["testing", "priority/p3", "status/ready-for-agent"]


@pytest.mark.parametrize(("state", "added"), [("closed", ["status/ready-for-agent"]), ("open", [])])
def test_an_issue_that_comes_back_can_be_built_again(state, added):
    gh = Gh([{"number": 12, "title": catcher.build_issue_title(TEST), "state": state, "body": ""}])
    catcher.open_or_update_flaky_tests("owner/repo", "7", 2, gh=gh)
    assert gh.labels("POST", "issues/12/labels") == added  # adds to the labels that are there
    assert not [sent for _, path, sent in gh.calls if path == "issues/12" and sent != [["state", "open"]]]


def test_this_repository_has_the_labels():
    # GitHub makes a new, grey label out of a name that it does not know.
    known = json.loads((ROOT / "bundles/skills/oss-maintainers/references/labels.json").read_text())
    assert set(catcher.LABELS) <= {label["name"] for label in known["labels"]}
