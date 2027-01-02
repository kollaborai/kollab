import asyncio
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from kollabor_engine.routes import profiles

from kollabor.llm import adapter_cli, node_runtime
from kollabor.llm.acp_bridge import ACPProfile
from kollabor_config.file_lock import locked_file


@pytest.fixture
def install_env(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(adapter_cli, "_find_cli", lambda *args: "")
    monkeypatch.setattr(node_runtime, "find_node", lambda: "/fake/node")
    monkeypatch.setattr(node_runtime, "find_npm", lambda _node: "/fake/npm")
    return tmp_path


def install(adapter):
    return asyncio.run(profiles.install_acp_adapter(profiles.AcpInstallRequest(adapter=adapter)))


def executable(home, adapter):
    builtin = ACPProfile.BUILTIN_PROFILES[adapter]
    return (home / ".local/share/kollab/acp-adapters" / builtin["managed_dir"]
            / "node_modules/.bin" / builtin["command"][0])


def make_executable(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n")
    path.chmod(0o755)


def test_concurrent_same_adapter_installs_once(install_env, monkeypatch):
    started = threading.Event()
    release = threading.Event()
    calls = []

    def npm(*args, **kwargs):
        calls.append(args)
        started.set()
        assert release.wait(5)
        make_executable(executable(install_env, "codex-cli"))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(profiles.subprocess, "run", npm)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(install, "codex-cli")
        assert started.wait(5)
        second = pool.submit(install, "codex-cli")
        release.set()
        results = [first.result(timeout=5), second.result(timeout=5)]
    assert all(result["success"] for result in results)
    assert len(calls) == 1


def test_failure_is_retried_and_nonexecutable_is_not_reused(install_env, monkeypatch):
    path = executable(install_env, "claude-code")
    path.parent.mkdir(parents=True)
    path.write_text("incomplete")
    path.chmod(0o644)
    calls = []

    def npm(*args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            return subprocess.CompletedProcess(args, 1, "", "failed")
        make_executable(path)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(profiles.subprocess, "run", npm)
    assert install("claude-code")["error"] == "install_failed"
    assert install("claude-code")["success"]
    assert len(calls) == 2


def test_different_adapters_install_in_parallel(install_env, monkeypatch):
    both_started = threading.Barrier(2)

    def npm(argv, **kwargs):
        both_started.wait(timeout=5)
        adapter = "codex-cli" if "codex" in argv[-1] else "claude-code"
        make_executable(executable(install_env, adapter))
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(profiles.subprocess, "run", npm)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(install, ("codex-cli", "claude-code")))
    assert all(result["success"] for result in results)


def test_lock_timeout_returns_install_timeout(install_env, monkeypatch):
    monkeypatch.setattr(profiles, "_ACP_INSTALL_TIMEOUT_SECONDS", 0.05)
    path = executable(install_env, "codex-cli")
    managed = path.parents[2]
    managed.parent.mkdir(parents=True)
    with locked_file(managed.with_name(managed.name + ".lock"), private=True):
        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(install, "codex-cli").result(timeout=5)
    assert result["error"] == "install_timeout"
