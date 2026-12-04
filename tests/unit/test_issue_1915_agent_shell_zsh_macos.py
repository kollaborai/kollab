"""On macOS the agent shell sandbox lets an ordinary shell command run (#1915).

zsh could not start inside the sandbox, so every agent terminal command exited 1 with no output.
The profile now allows what a shell needs (kernel information, /dev/null, one private temp
folder) and stays closed for credential stores, other folders and the network.
"""

from __future__ import annotations

import json
import platform
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from kollabor_agent import os_sandbox

ZSH = "/bin/zsh"
LAUNCHER = "/usr/bin/sandbox-exec"


def _mac_sandbox(monkeypatch, run_folder: Path, home: Path, command: str = "true", **options):
    monkeypatch.setattr(os_sandbox.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(os_sandbox.shutil, "which", lambda name: LAUNCHER)
    return os_sandbox.sandbox_argv([ZSH, "-c", command], run_folder, {"HOME": str(home)}, **options)


def _folders(tmp_path: Path) -> tuple[Path, Path]:
    run_folder, home = tmp_path / "run", tmp_path / "home"
    run_folder.mkdir()
    (home / ".kollab").mkdir(parents=True)
    (home / ".kollab" / "engine.token").write_text("canary-secret", encoding="utf-8")
    return run_folder, home


def test_the_mac_profile_allows_what_a_shell_needs_to_start(tmp_path, monkeypatch) -> None:
    run_folder, home = _folders(tmp_path)
    argv, _env = _mac_sandbox(monkeypatch, run_folder, home)

    assert argv[:2] == [LAUNCHER, "-p"]
    profile = argv[2]
    assert "(allow sysctl-read)" in profile  # zsh exits 1 without it
    assert '(allow file-write-data (literal "/dev/null"))' in profile


def test_the_mac_shell_gets_one_private_temp_folder(tmp_path, monkeypatch) -> None:
    run_folder, home = _folders(tmp_path)
    argv, env = _mac_sandbox(monkeypatch, run_folder, home)
    _argv, again = _mac_sandbox(monkeypatch, run_folder, home)

    scratch = Path(env["TMPDIR"])
    assert scratch.is_dir()
    assert stat.S_IMODE(scratch.stat().st_mode) == 0o700
    assert run_folder.resolve() not in (scratch, *scratch.parents)
    assert f"(allow file-write* (subpath {json.dumps(str(scratch))}))" in argv[2]
    assert again["TMPDIR"] == env["TMPDIR"]  # one folder per process, not one per command


def test_the_mac_profile_stays_closed(tmp_path, monkeypatch) -> None:
    run_folder, home = _folders(tmp_path)
    profile = _mac_sandbox(monkeypatch, run_folder, home)[0][2]
    token_store = json.dumps(str((home / ".kollab").resolve()))

    assert "(deny default)" in profile
    assert "(allow network*)" not in profile
    assert "(allow file-write* (subpath" in profile and "(allow file-write*)" not in profile
    # A run folder that holds a credential store (the home folder) must not make that store writable.
    assert f"(deny file-read* file-write* (subpath {token_store}))" in profile
    assert profile.index(token_store) > profile.rindex("(allow file-write*")  # the last matching rule wins
    assert "(allow network*)" in _mac_sandbox(monkeypatch, run_folder, home, network_access=True)[0][2]


def test_git_does_not_open_the_hidden_global_config_on_a_mac(tmp_path, monkeypatch) -> None:
    """~/.gitconfig is a hidden credential store, and git stops at a config file it may not open."""
    run_folder, home = _folders(tmp_path)
    _argv, env = _mac_sandbox(monkeypatch, run_folder, home)
    assert env["GIT_CONFIG_GLOBAL"] == "/dev/null"


def _run(run_folder: Path, home: Path, command: str) -> subprocess.CompletedProcess[str]:
    argv, env = os_sandbox.sandbox_argv([ZSH, "-c", command], run_folder, {"HOME": str(home), "PATH": "/usr/bin:/bin"})
    return subprocess.run(argv, cwd=run_folder, env=env, capture_output=True, text=True, timeout=30, check=False)


def _real_mac_sandbox() -> bool:
    """True on a Mac with zsh where a sandbox can start (it cannot inside another sandbox)."""
    if platform.system() != "Darwin" or not Path(ZSH).exists() or not shutil.which("sandbox-exec"):
        return False
    probe = subprocess.run(
        [LAUNCHER, "-p", "(version 1)(allow default)", "/usr/bin/true"], capture_output=True, check=False
    )
    return probe.returncode == 0


on_a_mac = pytest.mark.skipif(not _real_mac_sandbox(), reason="needs macOS, zsh and a sandbox that can start")


@on_a_mac
def test_zsh_runs_a_command_in_the_sandbox(tmp_path) -> None:
    run_folder, home = _folders(tmp_path)
    result = _run(run_folder, home, "echo hi")
    assert (result.returncode, result.stdout, result.stderr) == (0, "hi\n", "")


@on_a_mac
def test_dev_null_here_documents_and_mktemp_work_in_the_sandbox(tmp_path) -> None:
    run_folder, home = _folders(tmp_path)
    result = _run(run_folder, home, "ls no-such-file 2>/dev/null; cat <<EOF\nfrom a here-document\nEOF\nmktemp")
    assert result.stderr == ""
    lines = result.stdout.splitlines()
    assert lines[0] == "from a here-document"
    scratch = Path(os_sandbox.sandbox_argv([ZSH], run_folder, {})[1]["TMPDIR"])
    assert Path(lines[1]).is_file() and Path(lines[1]).parent == scratch


@on_a_mac
def test_the_sandbox_still_hides_credentials_and_refuses_writes_elsewhere(tmp_path) -> None:
    run_folder, home = _folders(tmp_path)
    outside = tmp_path / "outside-write"
    result = _run(
        run_folder,
        home,
        f"cat {home}/.kollab/engine.token; printf leaked > {outside}; printf writable > inside-write; echo done",
    )
    assert "canary-secret" not in result.stdout
    assert not outside.exists()
    assert (run_folder / "inside-write").read_text(encoding="utf-8") == "writable"
    assert result.stdout.endswith("done\n")


@on_a_mac
def test_a_home_run_folder_does_not_make_credential_stores_writable(tmp_path) -> None:
    _run_folder, home = _folders(tmp_path)
    result = _run(home, home, "printf planted > .kollab/planted; printf fine > notes.txt; echo done")
    assert not (home / ".kollab" / "planted").exists()
    assert (home / "notes.txt").read_text(encoding="utf-8") == "fine"
    assert result.stdout.endswith("done\n")


@on_a_mac
@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
def test_git_runs_in_the_sandbox_when_the_home_has_a_global_config(tmp_path) -> None:
    run_folder, home = _folders(tmp_path)
    (home / ".gitconfig").write_text("[user]\n\tname = canary-secret\n", encoding="utf-8")
    result = _run(run_folder, home, "git init -q . && git status --short && git config --global --list; echo done")
    assert "unable to access" not in result.stderr
    assert "canary-secret" not in result.stdout
    assert result.stdout.endswith("done\n")
    assert (run_folder / ".git").is_dir()
