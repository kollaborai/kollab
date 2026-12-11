"""OS-level confinement for unattended agent terminal commands (#1037)."""

import platform
import shlex
import shutil

import pytest

from kollabor_agent.shell_executor import ShellExecutor


def _assert_confined_or_failed_closed(result, private_file, outside_file):
    if result.error:
        assert "sandbox" in result.error.lower() or "bubblewrap" in result.error.lower()
        assert not outside_file.exists()
        return False

    assert result.success
    # Linux hides the run folder's sibling folders. macOS allows reads outside the credential
    # stores (docs/specs/agent-shell-os-sandbox.md), so there this file is readable.
    if platform.system() != "Darwin":
        assert "canary-secret" not in result.stdout
    assert not outside_file.exists()
    return True


@pytest.mark.asyncio
async def test_agent_shell_cannot_read_host_files_or_write_outside_run_folder(tmp_path):
    """An active sandbox blocks reads and writes outside the run folder."""
    run_folder = tmp_path / "run"
    private_folder = tmp_path / "private"
    run_folder.mkdir()
    private_folder.mkdir()
    private_file = private_folder / "credential"
    private_file.write_text("canary-secret", encoding="utf-8")
    outside_file = tmp_path / "outside-write"

    command = (
        f"cat {shlex.quote(str(private_file))}; "
        f"printf leaked > {shlex.quote(str(outside_file))}; "
        "printf writable > inside-write"
    )
    result = await ShellExecutor(agent_sandbox=True).run(
        command, cwd=run_folder, timeout=10
    )

    if not _assert_confined_or_failed_closed(result, private_file, outside_file):
        return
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
