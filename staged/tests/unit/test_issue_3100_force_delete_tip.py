"""Force branch deletion must compare the tip the user confirmed (#3100)."""

import pytest

from kollabor.code_service import git as code_git
from tests.unit.code_service.test_git_write import _act, _git, client, machine  # noqa: F401


@pytest.mark.asyncio
async def test_force_delete_rejects_a_moved_branch(client, machine):  # noqa: F811
    repo = machine.repo
    _git(repo, "switch", "-c", "topic")
    _git(repo, "commit", "--allow-empty", "-m", "first")
    tip = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "switch", "main")
    refusal = await _act(client, machine, "delete_branch", branchName="topic")
    assert refusal.status_code == 409
    _git(repo, "switch", "topic")
    _git(repo, "commit", "--allow-empty", "-m", "second")
    moved = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "switch", "main")
    response = await _act(client, machine, "delete_branch", branchName="topic", force=True, expectedTip=tip)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "branch_moved"
    assert _git(repo, "rev-parse", "refs/heads/topic").strip() == moved
    assert refusal.json()["error"]["tip"] == tip


@pytest.mark.asyncio
async def test_force_delete_requires_tip_and_deletes_unchanged_branch(client, machine):  # noqa: F811
    repo = machine.repo
    _git(repo, "branch", "topic")
    tip = _git(repo, "rev-parse", "refs/heads/topic").strip()
    missing = await _act(client, machine, "delete_branch", branchName="topic", force=True)
    assert missing.status_code == 400
    assert _git(repo, "rev-parse", "refs/heads/topic").strip() == tip
    result = await _act(client, machine, "delete_branch", branchName="topic", force=True, expectedTip=tip)
    assert result.status_code == 200
    assert result.json()["data"]["deleted"] == "topic"


@pytest.mark.asyncio
async def test_force_delete_preserves_branch_checked_out_during_worktree_check(client, machine, monkeypatch):  # noqa: F811
    repo = machine.repo
    _git(repo, "branch", "topic")
    tip = _git(repo, "rev-parse", "refs/heads/topic").strip()
    worktree = machine.home / "linked-topic"
    original_git = code_git._git
    worktree_added = False

    async def add_worktree_after_check(root, args, **kwargs):
        nonlocal worktree_added
        result = await original_git(root, args, **kwargs)
        if args[:2] == ["worktree", "list"] and not worktree_added:
            _git(repo, "worktree", "add", str(worktree), "topic")
            worktree_added = True
        return result

    monkeypatch.setattr(code_git, "_git", add_worktree_after_check)
    response = await _act(client, machine, "delete_branch", branchName="topic", force=True, expectedTip=tip)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "current_branch"
    assert _git(repo, "rev-parse", "refs/heads/topic").strip() == tip

@pytest.mark.asyncio
async def test_force_delete_rechecks_worktrees_before_ref_deletion(client, machine, monkeypatch):  # noqa: F811
    repo = machine.repo
    _git(repo, "branch", "topic")
    tip = _git(repo, "rev-parse", "refs/heads/topic").strip()
    worktree = machine.home / "late-linked-topic"
    original_git = code_git._git
    worktree_added = False

    async def add_worktree_after_ref_check(root, args, **kwargs):
        nonlocal worktree_added
        result = await original_git(root, args, **kwargs)
        if args[:2] == ["for-each-ref", "--format=%(worktreepath)"] and not worktree_added:
            _git(repo, "worktree", "add", str(worktree), "topic")
            worktree_added = True
        return result

    monkeypatch.setattr(code_git, "_git", add_worktree_after_ref_check)
    response = await _act(client, machine, "delete_branch", branchName="topic", force=True, expectedTip=tip)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "current_branch"
    assert _git(repo, "rev-parse", "refs/heads/topic").strip() == tip


@pytest.mark.asyncio
async def test_force_delete_preserves_worktree_added_after_final_check(client, machine, monkeypatch):  # noqa: F811
    repo = machine.repo
    _git(repo, "branch", "topic")
    tip = _git(repo, "rev-parse", "refs/heads/topic").strip()
    worktree = machine.home / "late-final-check-topic"
    original_git = code_git._git
    first_list_output = None

    async def add_worktree_after_final_list(root, args, **kwargs):
        nonlocal first_list_output
        result = await original_git(root, args, **kwargs)
        if args[:2] == ["worktree", "list"]:
            if first_list_output is None:
                first_list_output = result.stdout
            else:
                _git(repo, "worktree", "add", str(worktree), "topic")
                monkeypatch.setattr(code_git, "_git", original_git)
        return result

    monkeypatch.setattr(code_git, "_git", add_worktree_after_final_list)
    response = await _act(client, machine, "delete_branch", branchName="topic", force=True, expectedTip=tip)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "current_branch"
    assert _git(repo, "rev-parse", "refs/heads/topic").strip() == tip
