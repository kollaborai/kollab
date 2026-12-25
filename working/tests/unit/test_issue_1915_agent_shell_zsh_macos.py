"""On macOS the agent shell sandbox lets an ordinary shell command run (#1915).

zsh could not start inside the sandbox, so every agent terminal command exited 1 with no output.
The profile now allows what a shell needs (kernel information, /dev/null, one private temp
folder) and stays closed for credential stores, other folders and the network.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import stat
import subprocess
import sys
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
    assert '(sysctl-name "hw.pagesize_compat")' in profile  # zsh exits 1 without it
    assert '(allow file-write-data (literal "/dev/null"))' in profile


def test_each_mac_shell_gets_its_own_private_temp_folder(tmp_path, monkeypatch) -> None:
    """Review round 2: one folder shared by every shell let a sandbox read another's temp files."""
    run_folder, home = _folders(tmp_path)
    argv, env = _mac_sandbox(monkeypatch, run_folder, home)
    again_argv, again = _mac_sandbox(monkeypatch, run_folder, home)

    scratch, other = Path(env["TMPDIR"]), Path(again["TMPDIR"])
    assert scratch != other and scratch.parent == other.parent
    root = scratch.parent
    for folder in (scratch, root):
        assert folder.is_dir() and stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert run_folder.resolve() not in (scratch, *scratch.parents)
    profile = argv[2]
    deny_root = f"(deny file-read* file-write* (subpath {json.dumps(str(root))}))"
    allow_own = f"(allow file-read* file-write* (subpath {json.dumps(str(scratch))}))"
    assert profile.index("(allow file-read*)") < profile.index(deny_root) < profile.index(allow_own)
    assert json.dumps(str(other)) not in profile


def test_a_finished_command_leaves_no_temp_folder_and_dead_owners_are_cleaned(tmp_path, monkeypatch) -> None:
    run_folder, home = _folders(tmp_path)
    env = _mac_sandbox(monkeypatch, run_folder, home)[1]
    scratch = Path(env["TMPDIR"])
    os_sandbox.release_scratch(env)
    assert not scratch.exists()
    os_sandbox.release_scratch({"TMPDIR": str(run_folder)})  # never removes anything it did not create
    assert run_folder.is_dir()

    orphan = scratch.parent / "999999-left-by-a-crash"
    orphan.mkdir()
    _mac_sandbox(monkeypatch, run_folder, home)
    assert not orphan.exists()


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
    command = "ls no-such-file 2>/dev/null; cat <<EOF\nfrom a here-document\nEOF\nmktemp; echo $TMPDIR"
    result = _run(run_folder, home, command)
    assert result.stderr == ""
    lines = result.stdout.splitlines()
    assert lines[0] == "from a here-document"
    assert Path(lines[1]).is_file() and Path(lines[1]).parent == Path(lines[2])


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


# Review round 2 (#1916): what the profile must not open while it lets a shell run.


def test_the_mac_profile_names_the_kernel_values_a_shell_may_read(tmp_path, monkeypatch) -> None:
    run_folder, home = _folders(tmp_path)
    profile = _mac_sandbox(monkeypatch, run_folder, home)[0][2]
    assert "(allow sysctl-read)" not in profile  # never the whole tree
    assert '(sysctl-name "hw.pagesize_compat")' in profile  # the one zsh needs
    assert "kern.proc" not in profile


def test_the_mac_profile_hides_other_processes(tmp_path, monkeypatch) -> None:
    """A blanket process rule let a command read the arguments of every process of the same user."""
    run_folder, home = _folders(tmp_path)
    profile = _mac_sandbox(monkeypatch, run_folder, home)[0][2]
    assert "(allow process*)" not in profile
    assert "(allow process-fork)" in profile and "(allow process-exec*)" in profile
    assert profile.index("(deny process-info*)") < profile.index("(allow process-info* (target same-sandbox))")
    assert "(allow signal (target same-sandbox))" in profile


def test_a_mac_run_folder_cannot_be_the_disk_root_or_hold_the_home_folder(tmp_path, monkeypatch) -> None:
    """The run folder is the writable root: a folder above the home folder would open everything in it."""
    _run_folder, home = _folders(tmp_path)
    for broad in (Path("/"), Path("/usr"), tmp_path):
        with pytest.raises(os_sandbox.AgentShellSandboxError):
            _mac_sandbox(monkeypatch, broad, home)
    with pytest.raises(os_sandbox.AgentShellSandboxError):
        _mac_sandbox(monkeypatch, home / ".kollab", home)
    assert _mac_sandbox(monkeypatch, home, home)[0][0] == LAUNCHER  # the home folder itself stays allowed


def test_the_mac_profile_writes_paths_as_they_are_on_disk(tmp_path, monkeypatch) -> None:
    """An escaped letter in the profile matches no real path, so a rule for such a folder did nothing."""
    home = tmp_path / "José"
    run_folder = home / "prøjekt"
    run_folder.mkdir(parents=True)
    (home / ".kollab").mkdir()
    profile = _mac_sandbox(monkeypatch, run_folder, home)[0][2]
    assert "\\u00" not in profile
    assert f'(subpath "{run_folder.resolve()}")' in profile
    assert f'(subpath "{(home / ".kollab").resolve()}")' in profile


def test_git_config_under_dot_config_is_a_hidden_store(tmp_path, monkeypatch) -> None:
    run_folder, home = _folders(tmp_path)
    (home / ".config" / "git").mkdir(parents=True)
    profile = _mac_sandbox(monkeypatch, run_folder, home)[0][2]
    assert f"(deny file-read* file-write* (subpath {json.dumps(str((home / '.config' / 'git').resolve()))}))" in profile


PROCARGS = (
    "import ctypes, sys; libc = ctypes.CDLL(None, use_errno=True); "
    "mib = (ctypes.c_int * 3)(1, 49, int(sys.argv[1])); size = ctypes.c_size_t(0); "
    "print('args-readable' if libc.sysctl(mib, 3, None, ctypes.byref(size), None, 0) == 0 else 'args-hidden')"
)


@on_a_mac
def test_a_sandboxed_command_cannot_read_another_process_arguments(tmp_path) -> None:
    run_folder, home = _folders(tmp_path)
    python = shutil.which("python3", path="/usr/bin:/bin") or sys.executable
    outside = _run(run_folder, home, f"{python} -c {json.dumps(PROCARGS)} {os.getpid()}")
    own_shell = _run(run_folder, home, f"{python} -c {json.dumps(PROCARGS)} $$")
    assert outside.stdout.strip() == "args-hidden", outside.stderr
    assert own_shell.stdout.strip() == "args-readable", own_shell.stderr  # its own shell is in the same sandbox


@on_a_mac
def test_a_shell_can_stop_its_own_children_but_not_other_processes(tmp_path) -> None:
    run_folder, home = _folders(tmp_path)
    command = (
        "sleep 30 & kill $! && wait; echo stopped-child; "
        f"kill -0 {os.getpid()} 2>/dev/null || echo cannot-signal-outside"
    )
    result = _run(run_folder, home, command)
    assert result.stdout.splitlines() == ["stopped-child", "cannot-signal-outside"]


@on_a_mac
def test_credentials_stay_hidden_under_a_home_folder_with_an_accented_name(tmp_path) -> None:
    home = tmp_path / "José"
    run_folder = home / "prøjekt"
    run_folder.mkdir(parents=True)
    (home / ".kollab").mkdir()
    (home / ".kollab" / "engine.token").write_text("canary-secret", encoding="utf-8")
    result = _run(run_folder, home, f"cat '{home}/.kollab/engine.token'; printf writable > inside-write; echo done")
    assert "canary-secret" not in result.stdout
    assert (run_folder / "inside-write").read_text(encoding="utf-8") == "writable"
    assert result.stdout.endswith("done\n")


@on_a_mac
@pytest.mark.skipif(not shutil.which("git"), reason="needs git")
def test_git_is_quiet_when_its_config_folder_is_hidden(tmp_path) -> None:
    """git looks for ignore and attributes files in ~/.config/git; hidden, each command printed a warning."""
    run_folder, home = _folders(tmp_path)
    (home / ".config" / "git").mkdir(parents=True)
    (home / ".config" / "git" / "config").write_text("[http]\n\textraheader = canary-secret\n", encoding="utf-8")
    result = _run(run_folder, home, "git init -q . && git status --short && git config --list; echo done")
    assert result.stderr == ""
    assert "canary-secret" not in result.stdout
    assert result.stdout.endswith("done\n")


def test_the_mac_shell_keeps_git_settings_the_caller_passed(tmp_path, monkeypatch) -> None:
    run_folder, home = _folders(tmp_path)
    monkeypatch.setattr(os_sandbox.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(os_sandbox.shutil, "which", lambda name: LAUNCHER)
    passed = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "user.name", "GIT_CONFIG_VALUE_0": "Robot"}
    caller = {"HOME": str(home), **passed}
    env = os_sandbox.sandbox_argv([ZSH, "-c", "true"], run_folder, caller)[1]
    assert (env["GIT_CONFIG_KEY_0"], env["GIT_CONFIG_VALUE_0"]) == ("user.name", "Robot")
    assert env["GIT_CONFIG_COUNT"] == "3"
    assert {env["GIT_CONFIG_KEY_1"], env["GIT_CONFIG_KEY_2"]} == {"core.excludesFile", "core.attributesFile"}
    assert env["GIT_CONFIG_VALUE_1"] == env["GIT_CONFIG_VALUE_2"] == "/dev/null"


@on_a_mac
def test_a_shell_cannot_read_another_shells_temp_files(tmp_path) -> None:
    run_folder, home = _folders(tmp_path)
    first = _run(run_folder, home, "printf canary-secret > $TMPDIR/note && echo $TMPDIR/note")
    note = first.stdout.strip()
    assert Path(note).read_text(encoding="utf-8") == "canary-secret"
    second = _run(run_folder, home, f"cat {note}; printf tampered > {note}; echo done")
    assert "canary-secret" not in second.stdout
    assert Path(note).read_text(encoding="utf-8") == "canary-secret"
    assert second.stdout.endswith("done\n")


@pytest.mark.asyncio
@on_a_mac
async def test_the_agent_shell_removes_its_temp_folder_when_the_command_ends(tmp_path) -> None:
    from kollabor_agent.shell_executor import ShellExecutor

    run_folder, _home = _folders(tmp_path)
    result = await ShellExecutor(agent_sandbox=True).run("echo $TMPDIR", cwd=run_folder, timeout=20)
    scratch = Path(result.stdout.strip())
    assert result.success and scratch.name
    assert not scratch.exists()
