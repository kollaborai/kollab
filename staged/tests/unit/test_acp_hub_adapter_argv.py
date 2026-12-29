"""Real ACP adapters must not receive a Hub binding in process arguments."""

import shutil
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

from kollabor.llm.acp_bridge import ACPError, ACPProfile, ACPRunner
from kollabor.llm.acp_orchestrator import ACPOrchestrator


class _Hub:
    def __init__(self, socket_path: str) -> None:
        self._socket_server = SimpleNamespace(socket_path=socket_path)
        self.token = ""
        self.generation = 0

    def rotate_acp_hub_binding(self) -> tuple[str, int]:
        self.generation += 1
        self.token = f"synthetic-hub-binding-{self.generation}"
        return self.token, self.generation


def _process_argv(pid: int) -> list[list[str]]:
    """Read argv for an adapter and every currently running descendant."""
    try:
        root = psutil.Process(pid)
        processes = [root, *root.children(recursive=True)]
    except psutil.NoSuchProcess:
        return []
    argv = []
    for process in processes:
        try:
            argv.append(process.cmdline())
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return argv


def _adapter_executable(profile_name: str, cwd: str) -> str | None:
    """Return the executable the runner would start, or None when none is installed."""
    try:
        command, _env, _cwd = ACPProfile.builtin(profile_name, cwd=cwd).resolve(
            persist_cache=False
        )
    except ACPError as exc:
        if "adapter executable not found" in str(exc):
            return None
        raise
    return command[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("profile_name", "command"),
    (("claude-code", "claude-agent-acp"), ("codex-cli", "codex-acp")),
)
async def test_real_adapter_process_tree_argv_excludes_hub_binding(
    tmp_path, profile_name, command
):
    if _adapter_executable(profile_name, str(tmp_path)) is None:
        pytest.skip(f"{command} is not installed")

    hub = _Hub(str(tmp_path / "hub.sock"))
    orchestrator = ACPOrchestrator(
        SimpleNamespace(get_service=lambda _name: None), hub_plugin=hub
    )
    orchestrator._hub_token_dir = tmp_path / "hub-bindings"
    profile = ACPProfile.builtin(profile_name, cwd=str(tmp_path))
    runner = ACPRunner(
        profile,
        lifecycle_callback=orchestrator._runner_lifecycle,
        startup_timeout=30,
    )
    orchestrator._runner = runner

    try:
        await runner.start()
        assert runner._process is not None
        process_argv = _process_argv(runner._process.pid)
        assert process_argv, "the real adapter process tree should still be running"
        assert all(
            hub.token not in argument
            for process_arguments in process_argv
            for argument in process_arguments
        ), "Hub binding credential appeared in a real adapter process argument"
    finally:
        await runner.close()
        orchestrator._drop_hub_token_file()


@pytest.mark.parametrize("profile_name", ("claude-code", "codex-cli"))
def test_skip_guard_finds_managed_adapter_absent_from_path(
    tmp_path, monkeypatch, profile_name
):
    """A managed adapter absent from PATH must not be skipped."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("PATH", str(tmp_path / "no-bin"))
    monkeypatch.setattr(ACPProfile, "_login_shell_path", lambda self: "")
    command = ACPProfile.BUILTIN_PROFILES[profile_name]["command"][0]
    profile = ACPProfile.builtin(profile_name, cwd=str(tmp_path))
    executable = Path(profile._managed_adapter_path())
    executable.parent.mkdir(parents=True)
    executable.write_text("#!/bin/sh\n")
    executable.chmod(0o755)
    assert shutil.which(command) is None
    assert _adapter_executable(profile_name, str(tmp_path)) == str(executable)
