"""Exercise the ACP install transition against the shared executable resolver."""
from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path

import pytest
from kollabor_engine.routes import profiles

from kollabor.llm import executable_resolution, node_runtime


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="desktop shell PATH capture is POSIX-only")
async def test_install_changes_real_resolver_from_missing_to_available(monkeypatch, tmp_path):
    path_dir = tmp_path / "bin"
    path_dir.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("PATH", str(path_dir))
    monkeypatch.setenv("SHELL", "/bin/sh")

    capture_started = threading.Event()
    finish_capture = threading.Event()

    def slow_shell_capture(*_args):
        capture_started.set()
        finish_capture.wait(5)
        return str(path_dir)

    monkeypatch.setattr(executable_resolution, "_capture_path", slow_shell_capture)
    executable_resolution.invalidate()

    existing_harness = (
        tmp_path
        / ".local/share/kollab/acp-adapters/codex-2.5.0/node_modules/.bin/codex-acp"
    )
    existing_harness.parent.mkdir(parents=True)
    existing_harness.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    existing_harness.chmod(0o755)

    try:
        during_capture = await profiles.acp_availability()
        assert capture_started.wait(1)
        assert during_capture["harnesses"]["codex-cli"] == "available"
        assert during_capture["harnesses"]["claude-code"] == "unknown"
        assert during_capture["harnesses"]["opencode"] == "unknown"

        finish_capture.set()
        assert executable_resolution.wait_for_capture(2)
        before_install = await profiles.acp_availability()
        assert before_install["harnesses"] == {
            "claude-code": "missing",
            "codex-cli": "available",
            "opencode": "missing",
        }

        monkeypatch.setattr(node_runtime, "find_node", lambda: str(path_dir / "node"))
        monkeypatch.setattr(node_runtime, "find_npm", lambda _node: str(path_dir / "npm"))
        installed_harness = (
            tmp_path
            / ".local/share/kollab/acp-adapters/claude-0.119.2/node_modules/.bin/claude-agent-acp"
        )
        install_calls: list[list[str]] = []

        def install_package(argv, **_kwargs):
            install_calls.append(list(argv))
            prefix = Path(argv[argv.index("--prefix") + 1])
            target = prefix / "node_modules" / ".bin" / "claude-agent-acp"
            target.parent.mkdir(parents=True)
            target.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            target.chmod(0o755)
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

        monkeypatch.setattr(profiles.subprocess, "run", install_package)
        install_result = await profiles.install_acp_adapter(
            profiles.AcpInstallRequest(adapter="claude-code")
        )

        assert install_result["success"] is True
        assert Path(install_result["path"]) == installed_harness
        assert len(install_calls) == 1

        assert executable_resolution.wait_for_capture(2)
        after_install = await profiles.acp_availability()
        assert after_install["harnesses"] == {
            "claude-code": "available",
            "codex-cli": "available",
            "opencode": "missing",
        }
    finally:
        finish_capture.set()
