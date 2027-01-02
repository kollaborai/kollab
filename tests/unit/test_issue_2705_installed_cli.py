"""ACP adapters run the Claude Code or Codex CLI the person already has (#2705)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from kollabor.llm.acp_bridge import ACPProfile


def _script(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return path


def _claude_adapter(root: Path, bundled: str | None = "2.1.293") -> Path:
    """A managed Claude adapter install with the SDK's bundled CLI version."""
    modules = root / "node_modules"
    adapter = _script(modules / ".bin/claude-agent-acp", "exit 0")
    adapter.write_text("#!/usr/bin/env node\n")
    if bundled is not None:
        sdk = modules / "@anthropic-ai/claude-agent-sdk"
        sdk.mkdir(parents=True)
        (sdk / "package.json").write_text(json.dumps({"version": "0.3.293", "claudeCodeVersion": bundled}))
    return adapter


def _codex_adapter(root: Path, bundled: str = "0.165.0") -> Path:
    modules = root / "node_modules"
    adapter = _script(modules / ".bin/codex-acp", "exit 0")
    adapter.write_text("#!/usr/bin/env node\n")
    package = modules / "@openai/codex"
    package.mkdir(parents=True)
    (package / "package.json").write_text(json.dumps({"version": bundled}))
    return adapter


@pytest.fixture(autouse=True)
def quiet_login_shell(monkeypatch):
    """The person's PATH and login shell must not answer for these tests."""
    monkeypatch.setenv("SHELL", "/usr/bin/false")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")


@pytest.fixture
def cli_env():
    from kollabor.llm import adapter_cli

    def run(adapter: Path, search_path: str, home: Path) -> dict[str, str]:
        return adapter_cli.installed_cli_env(str(adapter), search_path=search_path, home=home, fixed_dirs=())

    return run


def test_newer_installed_claude_is_used(tmp_path, cli_env):
    adapter = _claude_adapter(tmp_path / "adapter")
    claude = _script(tmp_path / "bin/claude", 'echo "2.1.336 (Claude Code)"')

    assert cli_env(adapter, str(claude.parent), tmp_path) == {"CLAUDE_CODE_EXECUTABLE": str(claude)}


def test_older_installed_claude_keeps_the_bundled_copy(tmp_path, cli_env):
    adapter = _claude_adapter(tmp_path / "adapter")
    _script(tmp_path / "bin/claude", 'echo "2.0.9 (Claude Code)"')

    assert cli_env(adapter, str(tmp_path / "bin"), tmp_path) == {}


def test_no_installed_claude_keeps_the_bundled_copy(tmp_path, cli_env):
    adapter = _claude_adapter(tmp_path / "adapter")
    (tmp_path / "bin").mkdir()

    assert cli_env(adapter, str(tmp_path / "bin"), tmp_path) == {}


def test_installed_claude_is_used_when_no_copy_is_bundled(tmp_path, cli_env):
    adapter = _claude_adapter(tmp_path / "adapter", bundled=None)
    claude = _script(tmp_path / "bin/claude", 'echo "2.0.9 (Claude Code)"')

    assert cli_env(adapter, str(claude.parent), tmp_path) == {"CLAUDE_CODE_EXECUTABLE": str(claude)}


def test_installed_claude_with_unreadable_version_is_skipped(tmp_path, cli_env):
    adapter = _claude_adapter(tmp_path / "adapter")
    _script(tmp_path / "bin/claude", "exit 1")

    assert cli_env(adapter, str(tmp_path / "bin"), tmp_path) == {}


def test_newer_installed_codex_is_used(tmp_path, cli_env):
    adapter = _codex_adapter(tmp_path / "adapter")
    codex = _script(tmp_path / "bin/codex", 'echo "codex-cli 0.174.0"')

    assert cli_env(adapter, str(codex.parent), tmp_path) == {"CODEX_PATH": str(codex)}


def test_versions_compare_numerically(tmp_path, cli_env):
    adapter = _codex_adapter(tmp_path / "adapter", bundled="0.99.0")
    codex = _script(tmp_path / "bin/codex", 'echo "codex-cli 0.174.0"')

    assert cli_env(adapter, str(codex.parent), tmp_path) == {"CODEX_PATH": str(codex)}


def test_other_adapters_get_nothing(tmp_path, cli_env):
    adapter = _script(tmp_path / "adapter/node_modules/.bin/gemini", "exit 0")
    _script(tmp_path / "bin/claude", 'echo "9.0.0 (Claude Code)"')

    assert cli_env(adapter, str(tmp_path / "bin"), tmp_path) == {}


def test_local_bin_is_searched_under_a_bare_app_path(tmp_path):
    from kollabor.llm import adapter_cli

    adapter = _claude_adapter(tmp_path / "adapter")
    claude = _script(tmp_path / ".local/bin/claude", 'echo "2.1.336 (Claude Code)"')
    (tmp_path / "sys").mkdir()

    env = adapter_cli.installed_cli_env(str(adapter), search_path=str(tmp_path / "sys"), home=tmp_path)

    assert env == {"CLAUDE_CODE_EXECUTABLE": str(claude)}


def test_resolve_passes_the_installed_cli_to_the_adapter(monkeypatch, tmp_path):
    node = _script(tmp_path / ".nvm/versions/node/v22.2.0/bin/node", 'echo "v22.2.0"')
    adapter = _claude_adapter(tmp_path / ".local/share/kollab/acp-adapters/claude-0.89.0")
    claude = _script(tmp_path / "bin/claude", 'echo "2.1.336 (Claude Code)"')
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("PATH", str(claude.parent))
    monkeypatch.setenv("SHELL", "/usr/bin/false")
    monkeypatch.delenv("CLAUDE_CODE_EXECUTABLE", raising=False)
    monkeypatch.setattr(ACPProfile, "_login_shell_path", lambda self: "", raising=False)
    monkeypatch.setattr(ACPProfile, "_login_shell_node", lambda self: str(node))

    profile = ACPProfile.from_dict("claude-code", {"command": [str(adapter)], "cwd": str(tmp_path)})
    _command, env, _cwd = profile.resolve(persist_cache=False)

    assert env["CLAUDE_CODE_EXECUTABLE"] == str(claude)


def test_resolve_keeps_a_cli_path_the_person_set(monkeypatch, tmp_path):
    node = _script(tmp_path / ".nvm/versions/node/v22.2.0/bin/node", 'echo "v22.2.0"')
    adapter = _claude_adapter(tmp_path / ".local/share/kollab/acp-adapters/claude-0.89.0")
    _script(tmp_path / "bin/claude", 'echo "2.1.336 (Claude Code)"')
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    monkeypatch.setenv("SHELL", "/usr/bin/false")
    monkeypatch.setenv("CLAUDE_CODE_EXECUTABLE", os.path.join(str(tmp_path), "mine", "claude"))
    monkeypatch.setattr(ACPProfile, "_login_shell_path", lambda self: "", raising=False)
    monkeypatch.setattr(ACPProfile, "_login_shell_node", lambda self: str(node))

    profile = ACPProfile.from_dict("claude-code", {"command": [str(adapter)], "cwd": str(tmp_path)})
    _command, env, _cwd = profile.resolve(persist_cache=False)

    assert env["CLAUDE_CODE_EXECUTABLE"] == os.path.join(str(tmp_path), "mine", "claude")


def test_claude_only_the_login_shell_knows_is_used(tmp_path, monkeypatch, cli_env):
    """A Dock launch has launchd's PATH; nvm or npm prefixes live only in the login shell's PATH."""
    adapter = _claude_adapter(tmp_path / "adapter")
    claude = _script(tmp_path / "nvm/bin/claude", 'echo "2.1.336 (Claude Code)"')
    from kollabor.llm import executable_resolution

    monkeypatch.setenv("SHELL", str(_script(
        tmp_path / "login-sh", f'printf "__KOLLAB_PATH_BEGIN__{claude.parent}__KOLLAB_PATH_END__"'
    )))
    (tmp_path / "bare").mkdir()
    executable_resolution.invalidate()
    executable_resolution.search_path()
    assert executable_resolution.wait_for_capture(2)
    from kollabor.llm import adapter_cli

    assert adapter_cli.installed_cli_env(str(adapter), home=tmp_path) == {"CLAUDE_CODE_EXECUTABLE": str(claude)}
