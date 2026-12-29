"""OpenCode is installable from the connection check (#3497)."""

import asyncio
import subprocess
from pathlib import Path

from kollabor_engine.routes import profiles

from kollabor.llm.acp_bridge import ACPError, ACPProfile, ACPRunner


def test_check_offers_managed_opencode(monkeypatch):
    async def missing(_self):
        raise ACPError("ACP adapter executable not found: opencode")

    monkeypatch.setattr(ACPRunner, "start", missing)
    result = asyncio.run(profiles.check_provider(profiles.CreateProfileRequest(
        name="OpenCode", provider="acp", command=["opencode", "acp"]
    )))
    assert result.get("installable") == "opencode"
    assert "install_command" not in result


def test_check_offers_managed_opencode_for_windows_absolute_path(monkeypatch):
    async def missing(_self):
        raise ACPError("ACP adapter executable not found: opencode")

    monkeypatch.setattr(ACPRunner, "start", missing)
    result = asyncio.run(profiles.check_provider(profiles.CreateProfileRequest(
        name="OpenCode", provider="acp",
        command=[r"C:\Program Files\OpenCode\opencode.exe", "acp"],
    )))
    assert result.get("installable") == "opencode"
    assert "install_command" not in result


def test_managed_opencode_path_resolves_windows_absolute_command(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    profile = ACPProfile.from_dict("OpenCode", {
        "command": [r"C:\Program Files\OpenCode\opencode.exe", "acp"]
    })
    expected = tmp_path / ".local/share/kollab/acp-adapters/opencode-1.19.6/node_modules/.bin/opencode"
    assert profile._managed_adapter_path() == str(expected)


def test_install_uses_pinned_package_and_managed_path(monkeypatch, tmp_path):
    from kollabor.llm import node_runtime

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(node_runtime, "find_node", lambda: "/node/bin/node")
    monkeypatch.setattr(node_runtime, "find_npm", lambda _: "/node/bin/npm")
    seen = []

    def run(argv, **kwargs):
        seen.append(argv)
        if argv[0] == "/node/bin/npm":
            adapter = tmp_path / ".local/share/kollab/acp-adapters/opencode-1.19.6/node_modules/.bin/opencode"
            adapter.parent.mkdir(parents=True, exist_ok=True)
            adapter.write_text("#!/bin/sh\nexit 0\n")
            adapter.chmod(0o755)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    result = asyncio.run(profiles.install_acp_adapter(profiles.AcpInstallRequest(adapter="opencode")))
    builtin = ACPProfile.BUILTIN_PROFILES["opencode"]
    assert seen[0][-1] == builtin["install"].split()[-1]
    assert seen[0][-1].startswith("opencode-ai@")
    assert result["path"] == str(tmp_path / ".local/share/kollab/acp-adapters" /
                                 builtin["managed_dir"] / "node_modules/.bin/opencode")
    profile = ACPProfile.from_dict("OpenCode", {"command": ["opencode", "acp"]})
    assert profile._managed_adapter_path() == result["path"]
