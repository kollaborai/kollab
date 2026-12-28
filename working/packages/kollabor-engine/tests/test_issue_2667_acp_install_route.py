"""Kollab installs its own ACP adapters from its built-in list only (#2667)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi import HTTPException

from kollabor.llm.acp_bridge import ACPError, ACPProfile, ACPRunner


@pytest.fixture
def routes(monkeypatch, tmp_path):
    import kollabor_engine.routes.profiles as module

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    return module


def _found(monkeypatch, node="/n/bin/node", npm="/n/bin/npm"):
    from kollabor.llm import node_runtime

    monkeypatch.setattr(node_runtime, "find_node", lambda *a, **k: node)
    monkeypatch.setattr(node_runtime, "find_npm", lambda *a, **k: npm)


@pytest.mark.asyncio
@pytest.mark.parametrize("adapter", ["", "rm", "../claude-code", "claude-code; rm -rf /", "Claude Code"])
async def test_unknown_adapter_is_rejected_and_nothing_runs(routes, monkeypatch, adapter):
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a))
    _found(monkeypatch)

    with pytest.raises(HTTPException) as caught:
        await routes.install_acp_adapter(routes.AcpInstallRequest(adapter=adapter))

    assert caught.value.status_code == 400
    assert calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("adapter", ["claude-code", "codex-cli"])
async def test_runs_fixed_command_from_builtin_profiles(routes, monkeypatch, tmp_path, adapter):
    builtin = ACPProfile.BUILTIN_PROFILES[adapter]
    package = builtin["install"].split()[-1]  # "<pkg>@<version>" from the built-in list
    managed = tmp_path / ".local/share/kollab/acp-adapters" / builtin["managed_dir"]
    seen = {}

    def fake_run(argv, **kwargs):
        seen["argv"], seen["kwargs"] = argv, kwargs
        return subprocess.CompletedProcess(argv, 0, stdout="added 1 package", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    _found(monkeypatch)

    result = await routes.install_acp_adapter(routes.AcpInstallRequest(adapter=adapter))

    assert seen["argv"] == ["/n/bin/npm", "install", "--prefix", str(managed), "--no-save", package]
    assert seen["kwargs"]["timeout"] == 300
    assert seen["kwargs"]["capture_output"] is True
    assert seen["kwargs"].get("shell", False) is False
    assert str(Path("/n/bin")) in seen["kwargs"]["env"]["PATH"].split(":")[0]
    assert result["success"] is True
    assert result["path"] == str(managed / "node_modules/.bin" / builtin["command"][0])


@pytest.mark.asyncio
async def test_extra_request_fields_cannot_change_the_command(routes, monkeypatch):
    seen = {}
    monkeypatch.setattr(
        subprocess, "run",
        lambda argv, **k: seen.setdefault("argv", argv) and subprocess.CompletedProcess(argv, 0, "", ""),
    )
    _found(monkeypatch)

    request = routes.AcpInstallRequest(adapter="claude-code", package="evil@1", prefix="/etc")
    await routes.install_acp_adapter(request)

    assert "evil@1" not in seen["argv"]
    assert "/etc" not in seen["argv"]


@pytest.mark.asyncio
async def test_node_missing_is_reported_plainly(routes, monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a))
    _found(monkeypatch, node="", npm="")

    result = await routes.install_acp_adapter(routes.AcpInstallRequest(adapter="codex-cli"))

    assert result["success"] is False
    assert result["error"] == "node_missing"
    assert "Node.js" in result["message"]
    assert calls == []


@pytest.mark.asyncio
async def test_npm_failure_and_timeout_report_failure(routes, monkeypatch):
    _found(monkeypatch)
    monkeypatch.setattr(
        subprocess, "run",
        lambda argv, **k: subprocess.CompletedProcess(argv, 1, stdout="", stderr="EACCES"),
    )
    failed = await routes.install_acp_adapter(routes.AcpInstallRequest(adapter="claude-code"))
    assert failed["success"] is False and failed["error"] == "install_failed"

    def timeout(argv, **k):
        raise subprocess.TimeoutExpired(argv, 300)

    monkeypatch.setattr(subprocess, "run", timeout)
    slow = await routes.install_acp_adapter(routes.AcpInstallRequest(adapter="claude-code"))
    assert slow["success"] is False and slow["error"] == "install_timeout"


@pytest.mark.asyncio
async def test_check_reply_marks_builtin_adapter_installable(routes, monkeypatch):
    async def missing(_runner):
        raise ACPError("ACP adapter executable not found: claude-agent-acp")

    monkeypatch.setattr(ACPRunner, "start", missing)
    result = await routes.check_provider(
        routes.CreateProfileRequest(name="Claude Code", provider="acp", command=["claude-agent-acp"])
    )
    assert result["error"] == "adapter_not_found"
    assert result["installable"] == "claude-code"

    custom = await routes.check_provider(
        routes.CreateProfileRequest(name="Mine", provider="acp", command=["my-own-acp"])
    )
    assert "installable" not in custom
