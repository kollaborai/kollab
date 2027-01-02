"""Managed adapters can omit their private CLI and recover it later (#2707)."""
import json
import subprocess
from pathlib import Path

import pytest
from kollabor_engine.routes import profiles

from kollabor.llm import adapter_cli, node_runtime
from kollabor.llm.acp_bridge import ACPProfile


@pytest.mark.asyncio
@pytest.mark.parametrize("replacement", ["1.0.0", ""])
@pytest.mark.parametrize("key,cli,package,field", [
    ("claude-code", "claude", "@anthropic-ai/claude-agent-sdk", "claudeCodeVersion"),
    ("codex-cli", "codex", "@openai/codex", "version"),
])
async def test_install_and_recover_missing_or_old_cli(tmp_path, monkeypatch, key, cli, package, field, replacement):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(node_runtime, "find_node", lambda: "/fake/node")
    monkeypatch.setattr(node_runtime, "find_npm", lambda _: "/fake/npm")
    monkeypatch.setattr(adapter_cli, "_find_cli", lambda *args: "/fake/" + cli)
    version = ["9.0.0"]
    monkeypatch.setattr(adapter_cli, "_cli_version", lambda _: adapter_cli._version(version[0]))
    builtin = ACPProfile.BUILTIN_PROFILES[key]
    managed = tmp_path / ".local/share/kollab/acp-adapters" / builtin["managed_dir"]
    executable = managed / "node_modules/.bin" / builtin["command"][0]
    calls = []

    def npm(argv, **kwargs):
        if argv[0] != "/fake/npm":
            return subprocess.CompletedProcess(argv, 1, "", "")
        calls.append(argv)
        executable.parent.mkdir(parents=True, exist_ok=True)
        executable.write_text("#!/bin/sh\nexit 0\n")
        executable.chmod(0o755)
        manifest = managed / "node_modules" / package / "package.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps({field: "2.0.0"}))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", npm)
    result = await profiles.install_acp_adapter(profiles.AcpInstallRequest(adapter=key))
    assert result["success"]
    assert "--omit=optional" in calls[0]
    assert len(calls) == 1
    version[0] = replacement
    result = await profiles.check_provider(profiles.CreateProfileRequest(
        name=key, provider="acp", command=builtin["command"]))
    assert result["installable"] == key
    assert "install" in result["message"].lower()
    result = await profiles.install_acp_adapter(profiles.AcpInstallRequest(adapter=key))
    assert result["success"]
    assert "--omit=optional" not in calls[-1]
    assert len(calls) == 2
