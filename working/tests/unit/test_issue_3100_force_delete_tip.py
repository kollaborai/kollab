"""Force branch deletion must compare the tip the user confirmed (#3100)."""

import pytest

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
