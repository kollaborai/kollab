"""A harness finds Kollab's managed adapter by its command, whatever its name (#2664)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from kollabor.llm.acp_bridge import ACPProfile


def _install(home: Path, managed_dir: str, command: str) -> Path:
    path = home / ".local/share/kollab/acp-adapters" / managed_dir / "node_modules/.bin" / command
    path.parent.mkdir(parents=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return path


@pytest.mark.parametrize(
    "name, command, managed_dir",
    [
        ("Claude Code", "claude-agent-acp", "claude-0.119.2"),
        ("Codex", "codex-acp", "codex-2.5.0"),
        ("claude-code", "claude-agent-acp", "claude-0.119.2"),
    ],
)
def test_managed_adapter_found_by_command(monkeypatch, tmp_path, name, command, managed_dir):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    installed = _install(tmp_path, managed_dir, command)
    profile = ACPProfile.from_dict(name, {"command": [command]})

    assert os.path.realpath(profile._managed_adapter_path()) == os.path.realpath(installed)
    assert "npm install" in profile.install_guidance


def test_unknown_command_has_no_managed_adapter(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    profile = ACPProfile.from_dict("Claude Code", {"command": ["my-own-acp"]})

    assert profile._managed_adapter_path() == ""
