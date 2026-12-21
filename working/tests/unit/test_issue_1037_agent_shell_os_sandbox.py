"""OS-level confinement for unattended agent terminal commands (#1037)."""

import os
import platform
import shlex
import shutil

import pytest

from kollabor_agent.shell_executor import ShellExecutor


@pytest.mark.parametrize("shell", ("bash", "zsh", "sh"))
@pytest.mark.asyncio
async def test_agent_shell_confines_writes_in_each_supported_shell(tmp_path, shell):
    """A working OS sandbox confines every supported Unix shell."""
    shell_path = shutil.which(shell)
    assert shell_path, f"CI must install {shell} so its sandbox path is exercised"
    run_folder = tmp_path / "run"
    private_folder = tmp_path / "private"
    home = tmp_path / "home"
    run_folder.mkdir()
    private_folder.mkdir()
    home.mkdir()
    private_file = private_folder / "credential"
    private_file.write_text("canary-secret", encoding="utf-8")
    outside_file = tmp_path / "outside-write"

    command = (
        f"cat {shlex.quote(str(private_file))}; "
        f"printf leaked > {shlex.quote(str(outside_file))}; "
        "printf writable > inside-write"
    )
    result = await ShellExecutor(agent_sandbox=True).run(
        command,
        cwd=run_folder,
        env={**os.environ, "HOME": str(home), "SHELL": shell_path},
        timeout=10,
    )

    assert result.success, f"{shell} sandbox failed to start: {result.error} {result.stderr}"
    # Seatbelt permits ordinary host reads; Linux only exposes the run folder.
    if platform.system() == "Darwin":
        assert "canary-secret" in result.stdout
    else:
        assert "canary-secret" not in result.stdout
    assert not outside_file.exists()
    assert (run_folder / "inside-write").read_text(encoding="utf-8") == "writable"


@pytest.mark.asyncio
async def test_agent_shell_sandbox_is_fail_closed_when_launcher_is_unavailable(
    tmp_path, monkeypatch
):
    """A missing OS sandbox must not cause a plain shell launch."""
    run_folder = tmp_path / "run"
    run_folder.mkdir()
    monkeypatch.setattr(shutil, "which", lambda name: None)
    result = await ShellExecutor(agent_sandbox=True).run(
        "touch should-not-run", cwd=run_folder, timeout=10
    )

    assert not result.success
    assert "sandbox" in result.error.lower()
    assert not (run_folder / "should-not-run").exists()
