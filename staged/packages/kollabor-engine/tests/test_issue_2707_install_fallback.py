"""Adapters fall back to the full download if the installed CLI is too old."""
import json
import subprocess
from pathlib import Path

import pytest
from kollabor_engine.routes import profiles

from kollabor.llm import adapter_cli, node_runtime
from kollabor.llm.acp_bridge import ACPProfile


@pytest.mark.asyncio
@pytest.mark.parametrize("installed", [(1, 0, 0), None])
async def test_install_falls_back_to_bundled_cli(tmp_path, monkeypatch, installed):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(node_runtime, "find_node", lambda: "/fake/node")
    monkeypatch.setattr(node_runtime, "find_npm", lambda _: "/fake/npm")
    monkeypatch.setattr(adapter_cli, "_find_cli", lambda *args: "/fake/claude")
    monkeypatch.setattr(adapter_cli, "_cli_version", lambda _: installed)
    builtin = ACPProfile.BUILTIN_PROFILES["claude-code"]
    root = tmp_path / ".local/share/kollab/acp-adapters" / builtin["managed_dir"]
    calls = []

    def npm(argv, **kwargs):
        calls.append(argv.copy())
        binary = root / "node_modules/.bin/claude-agent-acp"
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_text("")
        binary.chmod(0o755)
        manifest = root / "node_modules/@anthropic-ai/claude-agent-sdk/package.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps({"claudeCodeVersion": "2.0.0"}))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", npm)
    result = await profiles.install_acp_adapter(profiles.AcpInstallRequest(adapter="claude-code"))
    assert result["success"]
    if installed:
        assert "--omit=optional" in calls[0]
        assert "--include=optional" in calls[1]
    else:
        assert len(calls) == 1
        assert "--omit=optional" not in calls[0]
    assert not (root / ".kollab-cli-required").exists()
