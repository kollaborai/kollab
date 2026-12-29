"""The managed OpenCode installer verifies its installed executable (#3497)."""

import subprocess
from pathlib import Path

from kollabor_engine.routes import profiles

from kollabor.llm import node_runtime


def _use_managed_node(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(node_runtime, "find_node", lambda: "/node/bin/node")
    monkeypatch.setattr(node_runtime, "find_npm", lambda _: "/node/bin/npm")


def test_install_fails_when_npm_does_not_create_opencode(monkeypatch, tmp_path):
    _use_managed_node(monkeypatch, tmp_path)
    monkeypatch.setattr(subprocess, "run", lambda argv, **kwargs: subprocess.CompletedProcess(argv, 0, "", ""))

    result = profiles._run_acp_install("opencode")

    assert result["success"] is False
    assert result["error"] == "install_failed"


def test_install_fails_when_opencode_version_check_fails(monkeypatch, tmp_path):
    _use_managed_node(monkeypatch, tmp_path)
    binary = tmp_path / ".local/share/kollab/acp-adapters/opencode-1.19.6/node_modules/.bin/opencode"

    def run(argv, **kwargs):
        if argv[0] == "/node/bin/npm":
            binary.parent.mkdir(parents=True, exist_ok=True)
            binary.write_text("#!/bin/sh\nexit 0\n")
            binary.chmod(0o755)
            return subprocess.CompletedProcess(argv, 0, "", "")
        return subprocess.CompletedProcess(argv, 1, "", "failed")

    monkeypatch.setattr(subprocess, "run", run)
    result = profiles._run_acp_install("opencode")

    assert result["success"] is False
    assert result["error"] == "install_failed"
