"""Adapter installation acquires a private Node runtime when needed."""
import subprocess
from pathlib import Path

import pytest
from kollabor_engine.routes import profiles

from kollabor.llm import adapter_cli, node_runtime


@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)


@pytest.mark.asyncio
@pytest.mark.parametrize("adapter", ["codex-cli", "claude-code"])
async def test_missing_node_installs_runtime_then_adapter(monkeypatch, adapter):
    calls = []
    monkeypatch.setattr(adapter_cli, "installed_cli_env", lambda _adapter: {})
    monkeypatch.setattr(node_runtime, "find_node", lambda: "")
    monkeypatch.setattr(node_runtime, "install_node", lambda: calls.append("node") or "/private/bin/node")
    monkeypatch.setattr(node_runtime, "find_npm", lambda node: "/private/bin/npm")

    def run(argv, **kwargs):
        calls.append("adapter")
        assert argv[0] == "/private/bin/npm"
        assert kwargs["env"]["PATH"].split(":")[0] == "/private/bin"
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    result = await profiles.install_acp_adapter(profiles.AcpInstallRequest(adapter=adapter))
    assert result["success"] is True
    assert calls == ["node", "adapter"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("reason", "message"), [
    ("offline", "No internet connection is available to install Node.js."),
    ("no_space", "There is not enough space to install Node.js."),
    ("checksum", "The Node.js download was damaged. Please try again."),
    ("unsupported", "This system does not support the Node.js runtime."),
    ("failed", "Node.js could not be installed. Please try again."),
])
async def test_runtime_failure_is_plain(monkeypatch, reason, message):
    monkeypatch.setattr(node_runtime, "find_node", lambda: "")

    def fail():
        raise node_runtime.NodeInstallError(reason)

    monkeypatch.setattr(node_runtime, "install_node", fail)
    result = await profiles.install_acp_adapter(profiles.AcpInstallRequest(adapter="codex-cli"))
    assert result["success"] is False
    assert result["message"] == message
    assert "nodejs.org" not in str(result)
    assert "npm install" not in str(result)


@pytest.mark.asyncio
async def test_existing_node_does_not_download(monkeypatch):
    monkeypatch.setattr(node_runtime, "find_node", lambda: "/existing/bin/node")
    monkeypatch.setattr(node_runtime, "find_npm", lambda node: "/existing/bin/npm")
    monkeypatch.setattr(node_runtime, "install_node", lambda: pytest.fail("unexpected download"))
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "", ""))
    result = await profiles.install_acp_adapter(profiles.AcpInstallRequest(adapter="codex-cli"))
    assert result["success"] is True
