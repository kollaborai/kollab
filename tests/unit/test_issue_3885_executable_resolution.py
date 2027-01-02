"""Regression coverage for desktop PATH resolution (#3885)."""
from __future__ import annotations

import os
import threading
import time


def test_managed_adapter_does_not_wait_for_slow_shell(monkeypatch, tmp_path):
    from kollabor.llm import executable_resolution
    from kollabor.llm.acp_bridge import ACPProfile

    managed = tmp_path / ".local/share/kollab/acp-adapters/codex-2.5.0/node_modules/.bin/codex-acp"
    managed.parent.mkdir(parents=True)
    managed.write_text("#!/bin/sh\nexit 0\n")
    managed.chmod(0o755)
    entered, release = threading.Event(), threading.Event()

    def blocked_capture(*_args):
        entered.set()
        release.wait(5)
        return None

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setattr(executable_resolution, "_capture_path", blocked_capture)
    monkeypatch.setattr("kollabor.llm.acp_bridge.installed_cli_env", lambda *args, **kwargs: {})
    executable_resolution.invalidate()
    try:
        start = time.monotonic()
        command, _, _ = ACPProfile.builtin("codex-cli", cwd=str(tmp_path)).resolve(persist_cache=False)
        assert time.monotonic() - start < 1
        assert command[0] == str(managed)
        assert entered.wait(1)
    finally:
        release.set()


def test_interactive_path_becomes_available_after_background_capture(monkeypatch, tmp_path):
    from kollabor.llm import executable_resolution
    from kollabor.llm.acp_bridge import ACPProfile

    executable = tmp_path / "interactive/bin/opencode"
    executable.parent.mkdir(parents=True)
    executable.write_text("#!/bin/sh\nexit 0\n")
    executable.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setattr(executable_resolution, "_capture_path", lambda *_args: str(executable.parent))
    executable_resolution.invalidate()
    executable_resolution.search_path()
    assert executable_resolution.wait_for_capture(2)
    profile = ACPProfile.from_dict("custom", {"command": ["opencode", "acp"], "cwd": str(tmp_path)})
    command, env, _ = profile.resolve(persist_cache=False)
    assert command == (str(executable), "acp")
    assert str(executable.parent) in env["PATH"].split(os.pathsep)


def test_availability_only_reports_missing_after_complete_capture(monkeypatch, tmp_path):
    import asyncio

    from kollabor.llm import acp_discovery, executable_resolution

    entered, release = threading.Event(), threading.Event()
    def capture(*_args):
        entered.set()
        release.wait(5)
        return "/usr/bin:/bin"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setattr(executable_resolution, "_capture_path", capture)
    executable_resolution.invalidate()
    try:
        first = asyncio.run(acp_discovery.harness_availability())
        assert first == {
            "claude-code": "unknown",
            "codex-cli": "unknown",
            "opencode": "unknown",
        }
        assert entered.wait(1)
        release.set()
        assert executable_resolution.wait_for_capture(2)
        assert asyncio.run(acp_discovery.harness_availability()) == {
            "claude-code": "missing",
            "codex-cli": "missing",
            "opencode": "missing",
        }
        managed = tmp_path / ".local/share/kollab/acp-adapters/codex-2.5.0/node_modules/.bin/codex-acp"
        managed.parent.mkdir(parents=True)
        managed.write_text("#!/bin/sh\nexit 0\n")
        managed.chmod(0o755)
        assert asyncio.run(acp_discovery.harness_availability()) == {
            "claude-code": "missing",
            "codex-cli": "available",
            "opencode": "missing",
        }
    finally:
        release.set()


def test_completed_shell_path_replaces_only_managed_fallback(monkeypatch, tmp_path):
    from kollabor.llm import executable_resolution
    from kollabor.llm.acp_bridge import ACPProfile

    managed = tmp_path / ".local/share/kollab/acp-adapters/codex-2.5.0/node_modules/.bin/codex-acp"
    interactive = tmp_path / "interactive/bin/codex-acp"
    for path in (managed, interactive):
        path.parent.mkdir(parents=True)
        path.write_text("#!/bin/sh\nexit 0\n")
        path.chmod(0o755)
    entered, release = threading.Event(), threading.Event()
    def capture(*_args):
        entered.set()
        release.wait(5)
        return str(interactive.parent)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setattr(executable_resolution, "_capture_path", capture)
    monkeypatch.setattr("kollabor.llm.acp_bridge.installed_cli_env", lambda *args, **kwargs: {})
    executable_resolution.invalidate()
    try:
        profile = ACPProfile.builtin("codex-cli", cwd=str(tmp_path))
        assert profile.resolve()[0][0] == str(managed)
        assert entered.wait(1)
        release.set()
        assert executable_resolution.wait_for_capture(2)
        assert profile.resolve()[0][0] == str(interactive)
    finally:
        release.set()


def test_concurrent_path_requests_share_pending_capture(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from kollabor.llm import executable_resolution

    entered, release = threading.Event(), threading.Event()
    calls = []
    def capture(*_args):
        calls.append(1)
        entered.set()
        release.wait(5)
        return "/usr/bin:/bin"
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setattr(executable_resolution, "_capture_path", capture)
    executable_resolution.invalidate()
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda _: executable_resolution.search_path(), range(16)))
        assert entered.wait(2)
        executable_resolution.invalidate()
        executable_resolution.search_path()
        assert calls == [1]
    finally:
        release.set()
        assert executable_resolution.wait_for_capture(2)


def test_noisy_shell_is_framed_and_incomplete_path_is_unknown(monkeypatch, tmp_path):
    from kollabor.llm import executable_resolution

    shell = tmp_path / "shell"
    shell.write_text(
        "#!/bin/sh\n"
        "printf 'startup noise\\n__KOLLAB_PATH_BEGIN__/usr/bin:/bin__KOLLAB_PATH_END__\\nmore noise\\n'\n"
    )
    shell.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert executable_resolution._capture_path(str(shell)) == "/usr/bin:/bin"
    monkeypatch.setenv("SHELL", str(shell))
    monkeypatch.setattr(executable_resolution, "_capture_path", lambda *_args: "/usr/bin:relative")
    executable_resolution.invalidate()
    executable_resolution.search_path()
    assert executable_resolution.wait_for_capture(2)
    assert not executable_resolution.capture_complete()
    monkeypatch.setenv("PATH", "/usr/bin:relative")
    monkeypatch.setattr(executable_resolution, "_capture_path", lambda *_args: "/usr/bin")
    executable_resolution.invalidate()
    executable_resolution.search_path()
    assert executable_resolution.wait_for_capture(2)
    assert not executable_resolution.capture_complete()


def test_empty_captured_path_is_complete(monkeypatch, tmp_path):
    from kollabor.llm import executable_resolution

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(executable_resolution, "_capture_path", lambda *_args: "")
    executable_resolution.invalidate()
    executable_resolution.search_path()
    assert executable_resolution.wait_for_capture(2)
    assert executable_resolution.capture_complete()


def test_real_zsh_reads_only_throwaway_interactive_path(monkeypatch, tmp_path):
    import shlex
    from pathlib import Path

    import pytest

    from kollabor.llm import executable_resolution

    shell = Path("/bin/zsh")
    if not shell.is_file():
        pytest.skip("zsh is not installed")
    binary = tmp_path / "interactive-bin" / "opencode"
    binary.parent.mkdir()
    binary.write_text("#!/bin/sh\nexit 0\n")
    binary.chmod(0o755)
    (tmp_path / ".zshrc").write_text(
        f"print startup-noise\nexport PATH={shlex.quote(str(binary.parent))}:/usr/bin:/bin\n"
    )
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ZDOTDIR", str(tmp_path))
    monkeypatch.setenv("SHELL", str(shell))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    executable_resolution.invalidate()
    executable_resolution.search_path()
    assert executable_resolution.wait_for_capture(3)
    assert executable_resolution.capture_complete()
    assert executable_resolution.which("opencode") == str(binary)


def test_blocked_zsh_does_not_delay_managed_adapter(monkeypatch, tmp_path):
    from pathlib import Path

    import pytest

    from kollabor.llm import executable_resolution
    from kollabor.llm.acp_bridge import ACPProfile

    shell = Path("/bin/zsh")
    if not shell.is_file():
        pytest.skip("zsh is not installed")
    gate = tmp_path / "gate"
    os.mkfifo(gate)
    (tmp_path / ".zshrc").write_text('read -r reply < "$HOME/gate"\nexport PATH=/usr/bin:/bin\n')
    adapter = tmp_path / ".local/share/kollab/acp-adapters/codex-2.5.0/node_modules/.bin/codex-acp"
    adapter.parent.mkdir(parents=True)
    adapter.write_text("#!/bin/sh\nexit 0\n")
    adapter.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ZDOTDIR", str(tmp_path))
    monkeypatch.setenv("SHELL", str(shell))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr("kollabor.llm.acp_bridge.installed_cli_env", lambda *args, **kwargs: {})
    executable_resolution.invalidate()
    started = time.monotonic()
    command, _, _ = ACPProfile.builtin("codex-cli", cwd=str(tmp_path)).resolve(persist_cache=False)
    assert time.monotonic() - started < 1
    assert command[0] == str(adapter)
    assert not executable_resolution.capture_complete()

    def unblock():
        with gate.open("w") as writer:
            writer.write("continue\n")
    writer = threading.Thread(target=unblock, daemon=True)
    writer.start()
    assert executable_resolution.wait_for_capture(5)
    writer.join(timeout=5)
    assert not writer.is_alive()
    assert executable_resolution.capture_complete()


def test_vendor_cli_prefers_same_interactive_path_as_adapter(monkeypatch, tmp_path):
    from kollabor.llm import adapter_cli, executable_resolution

    inherited = tmp_path / "inherited" / "codex"
    interactive = tmp_path / "interactive" / "codex"
    for binary in (inherited, interactive):
        binary.parent.mkdir()
        binary.write_text("#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(inherited.parent))
    monkeypatch.setattr(executable_resolution, "_capture_path", lambda *_args: str(interactive.parent))
    executable_resolution.invalidate()
    executable_resolution.search_path()
    assert executable_resolution.wait_for_capture(2)
    assert adapter_cli._find_cli("codex", None, tmp_path, ()) == str(interactive)


def test_retry_retains_previous_path_while_refresh_is_pending(monkeypatch, tmp_path):
    from kollabor.llm import executable_resolution

    interactive = tmp_path / "interactive"
    interactive.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setattr(executable_resolution, "_capture_path", lambda *_args: str(interactive))
    executable_resolution.invalidate()
    executable_resolution.search_path()
    assert executable_resolution.wait_for_capture(2)
    before = executable_resolution.search_path()
    entered, release = threading.Event(), threading.Event()
    def capture(*_args):
        entered.set()
        release.wait(5)
        return str(interactive)
    monkeypatch.setattr(executable_resolution, "_capture_path", capture)
    try:
        executable_resolution.invalidate()
        assert entered.wait(2)
        assert executable_resolution.search_path() == before
        assert not executable_resolution.capture_complete()
    finally:
        release.set()
        assert executable_resolution.wait_for_capture(2)
