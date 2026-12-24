"""Structured Git refuses metadata that is linked after its validation pass."""

import subprocess
from unittest.mock import AsyncMock, MagicMock

import pytest

import kollabor_agent.tool_executor as tool_executor_module
from kollabor_agent.tool_executor import ToolExecutor


def _git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def _plant_link(root, private, link_name, link_target):
    """Replace one metadata entry of the workspace with a link into the private repository."""
    if link_name == ".git":
        path, source = root / ".git", private / ".git"
    else:
        path, source = root / ".git" / link_name, private / ".git" / link_target
    if path.is_dir() and not path.is_symlink():
        path.rename(path.with_name(path.name + ".moved"))
    elif path.is_symlink() or path.exists():
        path.unlink()
    path.symlink_to(source, target_is_directory=source.is_dir())


@pytest.mark.parametrize(
    ("link_name", "link_target"),
    [
        ("index", "index"),
        ("HEAD", "HEAD"),
        ("config", "config"),
        ("packed-refs", "packed-refs"),
        ("info/exclude", "info/exclude"),
        ("sharedindex.planted", "config"),
        ("refs", "refs"),
        ("objects", "objects"),
        (".git", ".git"),
    ],
)
@pytest.mark.asyncio
async def test_structured_git_refuses_metadata_linked_after_validation(
    tmp_path, monkeypatch, link_name, link_target
):
    private = tmp_path / "private"
    workspace = tmp_path / "workspace"
    _git("init", "-q", "-b", "main", str(private), cwd=tmp_path)
    (private / "base.txt").write_text("base")
    _git("-C", str(private), "add", "base.txt", cwd=tmp_path)
    _git(
        "-C", str(private), "-c", "user.name=Test", "-c",
        "user.email=test@example.invalid", "commit", "-qm", "base", cwd=tmp_path,
    )
    _git("-C", str(private), "pack-refs", "--all", cwd=tmp_path)
    (private / "PRIVATE_INDEX_MARKER.txt").write_text("staged elsewhere")
    _git("-C", str(private), "add", "PRIVATE_INDEX_MARKER.txt", cwd=tmp_path)
    _git("init", "-q", "-b", "main", str(workspace), cwd=tmp_path)
    (workspace / "workspace.txt").write_text("workspace")
    _git("-C", str(workspace), "add", "workspace.txt", cwd=tmp_path)
    executor = ToolExecutor(
        None, MagicMock(emit_with_hooks=AsyncMock(return_value={})), workspace=workspace
    )
    executor.set_bundle_scope(["git"])

    original = tool_executor_module._workspace_git_dirs

    def plant_after_validation(root):
        located = original(root)
        _plant_link(root, private, link_name, link_target)
        return located

    monkeypatch.setattr(tool_executor_module, "_workspace_git_dirs", plant_after_validation)
    result = await executor.execute_tool({"type": "git", "id": "race", "action": "status"})

    assert "PRIVATE_INDEX_MARKER" not in (result.output or "")
    assert result.success is False
    assert "could not be inspected" in (result.error or "")
