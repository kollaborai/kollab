"""On Linux the agent shell sandbox hides credential stores inside the run folder too (#1918).

With the home folder as run folder, the stores under it were part of the writable run-folder
mount: a shell command could read and write them.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from kollabor_agent import os_sandbox

BWRAP = "/usr/bin/bwrap"


def _home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh" / "id").write_text("canary-secret", encoding="utf-8")
    (home / ".netrc").write_text("canary-secret", encoding="utf-8")
    (home / "notes.txt").write_text("plain", encoding="utf-8")
    return home


def _linux_argv(monkeypatch, run_folder: Path, home: Path) -> list[str]:
    monkeypatch.setattr(os_sandbox.shutil, "which", lambda name: BWRAP)
    return os_sandbox._linux_sandbox_argv(["/bin/sh", "-c", "true"], run_folder, {"HOME": str(home)}, False)[0]


def _follows(args: list[str], *wanted: str) -> bool:
    return any(tuple(args[i : i + len(wanted)]) == wanted for i in range(len(args)))


def test_credential_stores_inside_the_run_folder_are_masked_on_its_mount(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    args = _linux_argv(monkeypatch, home, home)

    assert _follows(args, "--tmpfs", "/dev/shm/.ssh")
    assert _follows(args, "--ro-bind", "/dev/null", "/dev/shm/.netrc")
    # A mask must come after the run folder is mounted, or the mount would cover it.
    assert args.index("/dev/shm/.ssh") > args.index("--bind")
    assert args.index("/dev/shm/.ssh") < args.index("--chdir")


def test_a_credential_store_cannot_be_the_run_folder(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    with pytest.raises(os_sandbox.AgentShellSandboxError):
        _linux_argv(monkeypatch, home / ".ssh", home)


def test_a_project_run_folder_keeps_its_masks(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    project = home / "dev" / "project"
    project.mkdir(parents=True)
    args = _linux_argv(monkeypatch, project, home)

    assert _follows(args, "--tmpfs", str(home / ".ssh"))
    assert _follows(args, "--ro-bind", "/dev/null", str(home / ".netrc"))


def _run(run_folder: Path, home: Path, command: str) -> subprocess.CompletedProcess[str]:
    host_env = {"HOME": str(home), "PATH": "/usr/bin:/bin"}
    argv, env = os_sandbox.sandbox_argv(["/bin/sh", "-c", command], run_folder, host_env)
    return subprocess.run(argv, cwd=run_folder, env=env, capture_output=True, text=True, timeout=30, check=False)


def _real_linux_sandbox() -> bool:
    """True on Linux where bubblewrap can start a sandbox (it cannot where user namespaces are off)."""
    bwrap = shutil.which("bwrap")
    if platform.system() != "Linux" or not bwrap:
        return False
    probe = subprocess.run(
        [bwrap, "--unshare-user", "--ro-bind", "/", "/", "true"], capture_output=True, check=False
    )
    return probe.returncode == 0


on_linux = pytest.mark.skipif(not _real_linux_sandbox(), reason="needs Linux and a bubblewrap that can start")


@on_linux
def test_a_home_run_folder_hides_its_credential_stores(tmp_path) -> None:
    home = _home(tmp_path)
    result = _run(home, home, "cat .ssh/id .netrc; printf planted > .ssh/planted; echo done")

    assert "canary-secret" not in result.stdout
    assert not (home / ".ssh" / "planted").exists()
    assert result.stdout.endswith("done\n")


@on_linux
def test_a_home_run_folder_keeps_a_missing_credential_directory_isolated(tmp_path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    result = _run(home, home, "mkdir -p .ssh && printf planted > .ssh/id && cat .ssh/id")

    assert result.returncode == 0, result.stderr
    assert result.stdout == "planted"
    assert not (home / ".ssh").exists()


@on_linux
def test_a_home_run_folder_still_reads_and_writes_ordinary_files(tmp_path) -> None:
    home = _home(tmp_path)
    result = _run(home, home, "cat notes.txt; printf written > new.txt")

    assert result.stdout == "plain"
    assert (home / "new.txt").read_text(encoding="utf-8") == "written"


@on_linux
def test_a_home_run_folder_masks_a_symlinked_credential_directory(tmp_path) -> None:
    home = _home(tmp_path)
    shutil.rmtree(home / ".ssh")
    (home / ".ssh").symlink_to("/etc", target_is_directory=True)

    with pytest.raises(os_sandbox.AgentShellSandboxError):
        os_sandbox.sandbox_argv(["/bin/sh", "-c", "cat .ssh/hostname"], home, {"HOME": str(home)})


@on_linux
def test_a_home_run_folder_masks_a_symlinked_credential_file(tmp_path) -> None:
    home = _home(tmp_path)
    (home / ".netrc").unlink()
    (home / ".netrc").symlink_to("/etc/hostname")

    with pytest.raises(os_sandbox.AgentShellSandboxError):
        os_sandbox.sandbox_argv(["/bin/sh", "-c", "cat .netrc"], home, {"HOME": str(home)})
