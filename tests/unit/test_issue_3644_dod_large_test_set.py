"""The DoD collector must inspect bounded large test changes completely."""

import pytest

from unit.test_pr_gates_dod import BASE_TIP, HEAD_SHA, PR_NUM, _install_fake_gh, pr_gates_dod


def install_test_tree(monkeypatch, count):
    pull = {
        "title": "fix: test",
        "body": "Fixes #3644",
        "base": {"ref": "main", "sha": BASE_TIP},
        "head": {"sha": HEAD_SHA},
    }
    _install_fake_gh(monkeypatch, [], pull, BASE_TIP, {"rest": {}})
    previous_gh = pr_gates_dod._gh
    entries = [
        {"path": f"tests/unit/test_{i:04}.py", "type": "blob", "mode": "100644",
         "sha": f"{i:040x}", "size": 1}
        for i in range(count)
    ]

    def fake_gh(*args):
        if args[1] == f"repos/o/r/git/trees/{HEAD_SHA}?recursive=1":
            return {"truncated": False, "tree": entries}
        return previous_gh(*args)

    fetched = []

    def fake_blob(endpoint, limit):
        sha = endpoint.rsplit("/", 1)[1]
        fetched.append(sha)
        return {"sha": sha, "size": 1, "encoding": "base64", "content": "eA=="}

    monkeypatch.setattr(pr_gates_dod, "_gh", fake_gh)
    monkeypatch.setattr(pr_gates_dod, "_gh_blob", fake_blob)
    return entries, fetched


def test_inspects_every_file_at_larger_bound(monkeypatch):
    entries, fetched = install_test_tree(monkeypatch, 512)
    data = pr_gates_dod.collect_pr_data("o/r", PR_NUM)
    assert set(data.changed_file_contents) == {entry["path"] for entry in entries}
    assert fetched == [entry["sha"] for entry in entries]
    assert set(data.changed_file_contents.values()) == {"x"}


def test_rejects_over_bound_before_fetching_any_blob(monkeypatch):
    _, fetched = install_test_tree(monkeypatch, 513)
    with pytest.raises(RuntimeError, match="too many changed test files"):
        pr_gates_dod.collect_pr_data("o/r", PR_NUM)
    assert fetched == []
