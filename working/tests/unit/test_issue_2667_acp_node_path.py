"""ACP adapters find node under a bare launchd PATH (#2667)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from kollabor.llm import acp_bridge
from kollabor.llm.acp_bridge import ACPProfile


@pytest.fixture
def bare_path(tmp_path):
    """A launchd-style PATH of system folders with no node in them.

    The real /usr/bin holds node on many Linux hosts, so the folders are empty stand-ins.
    """
    folders = [tmp_path / "sys" / name for name in ("usr-bin", "bin", "usr-sbin", "sbin")]
    for folder in folders:
        folder.mkdir(parents=True)
    return os.pathsep.join(str(folder) for folder in folders)


def _fake_tool(directory: Path, name: str, version: str = "v20.11.0") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    body = f'echo "{version}"' if name == "node" else "echo 10.0.0"
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return path


def _finder():
    from kollabor.llm import node_runtime

    return node_runtime


def test_finds_newest_nvm_node_under_bare_path(tmp_path, bare_path):
    _fake_tool(tmp_path / ".nvm/versions/node/v18.19.0/bin", "node", "v18.19.0")
    newest = _fake_tool(tmp_path / ".nvm/versions/node/v22.2.0/bin", "node", "v22.2.0")
    _fake_tool(tmp_path / ".nvm/versions/node/v9.0.0/bin", "node", "v9.0.0")

    found = _finder().find_node(search_path=bare_path, home=tmp_path, fixed_dirs=())

    assert found == str(newest)


def test_nvm_versions_sort_numerically_not_lexically(tmp_path, bare_path):
    _fake_tool(tmp_path / ".nvm/versions/node/v9.11.0/bin", "node", "v9.11.0")
    newest = _fake_tool(tmp_path / ".nvm/versions/node/v20.0.0/bin", "node", "v20.0.0")
    _fake_tool(tmp_path / ".nvm/versions/node/v18.0.0/bin", "node", "v18.0.0")

    assert _finder().find_node(search_path=bare_path, home=tmp_path, fixed_dirs=()) == str(newest)


def test_node_on_path_wins_over_version_managers(tmp_path, bare_path):
    on_path = _fake_tool(tmp_path / "bin", "node")
    _fake_tool(tmp_path / ".nvm/versions/node/v22.2.0/bin", "node", "v22.2.0")

    found = _finder().find_node(search_path=f"{tmp_path / 'bin'}{os.pathsep}{bare_path}", home=tmp_path)

    assert found == str(on_path)


def test_rejects_node_older_than_18(tmp_path, bare_path):
    _fake_tool(tmp_path / ".nvm/versions/node/v16.20.0/bin", "node", "v16.20.0")

    assert _finder().find_node(search_path=bare_path, home=tmp_path, fixed_dirs=()) == ""


def test_homebrew_fallback_locations(tmp_path, bare_path):
    brew = _fake_tool(tmp_path / "opt/homebrew/bin", "node")

    found = _finder().find_node(
        search_path=bare_path, home=tmp_path, fixed_dirs=(str(tmp_path / "opt/homebrew/bin"),)
    )

    assert found == str(brew)


def test_find_npm_prefers_sibling_of_node(tmp_path, bare_path):
    node = _fake_tool(tmp_path / "bin", "node")
    npm = _fake_tool(tmp_path / "bin", "npm")

    assert _finder().find_npm(str(node), search_path=bare_path) == str(npm)


def test_no_node_returns_empty(tmp_path, bare_path):
    assert _finder().find_node(search_path=bare_path, home=tmp_path, fixed_dirs=()) == ""


def test_adapter_child_env_puts_node_folder_first(monkeypatch, tmp_path, bare_path):
    node = _fake_tool(tmp_path / ".nvm/versions/node/v22.2.0/bin", "node", "v22.2.0")
    adapter = tmp_path / ".local/share/kollab/acp-adapters/claude-0.89.0/node_modules/.bin/claude-agent-acp"
    adapter.parent.mkdir(parents=True)
    adapter.write_text("#!/usr/bin/env node\n")
    adapter.chmod(0o755)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("PATH", bare_path)
    monkeypatch.setenv("SHELL", "/usr/bin/false")
    monkeypatch.setattr(ACPProfile, "_login_shell_path", lambda self: "", raising=False)
    monkeypatch.setattr(ACPProfile, "_login_shell_node", lambda self: "")

    profile = ACPProfile.from_dict("claude-code", {"command": ["claude-agent-acp"], "cwd": str(tmp_path)})
    _command, env, _cwd = profile.resolve(persist_cache=False)

    entries = env["PATH"].split(os.pathsep)
    assert str(node.parent) in entries
    assert entries.index(str(node.parent)) < entries.index(bare_path.split(os.pathsep)[0])
    assert env["ACP_NODE"] == str(node)


def test_module_exposed_from_bridge():
    assert hasattr(acp_bridge, "find_node")
