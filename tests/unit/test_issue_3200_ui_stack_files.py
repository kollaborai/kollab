"""The UI review stack sees the worktree and its tools, and nothing else of the home folder (#3200)."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.readme_shots import ui_stack

FRONTEND = "packages/kollabor-webui/frontend"

FRONTEND = "packages/kollabor-webui/frontend"

# Stands in for `ui_stack.py start`: it tries each path that it gets and writes down what worked.
PROBE = """
import json, os, sys
from pathlib import Path

out = Path(sys.argv[sys.argv.index("--dir") + 1])


def works(action):
    try:
        action()
        return True
    except OSError:
        return False


def write(path):
    with open(path / "left-by-the-stack" if path.is_dir() else path, "a") as handle:
        handle.write("x")


asked = json.loads((out / "asked.json").read_text())
answer = {
    "read": {p: works(lambda: os.listdir(p) if os.path.isdir(p) else Path(p).read_text()) for p in asked["read"]},
    "listed": {p: sorted(os.listdir(p)) for p in asked["read"] if works(lambda: os.listdir(p))},
    "write": {p: works(lambda: write(Path(p))) for p in asked["write"]},
    "env": dict(os.environ),
}
(out / "answer.json").write_text(json.dumps(answer))
sys.exit(asked.get("code", 0))
"""


def limits_start():
    if os.path.exists("/usr/bin/sandbox-exec"):
        return True
    return bool(shutil.which("bwrap")) and not subprocess.run(
        ["bwrap", "--dev-bind", "/", "/", "true"], capture_output=True).returncode


needs_limits = pytest.mark.skipif(not limits_start(), reason="neither sandbox-exec nor a bwrap that starts")


def git(folder, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=folder, check=True,
                   capture_output=True)


class Computer:
    def __init__(self, root):
        self.home = root / "person"
        self.wt = self.home / "work" / "checkout"
        self.out = self.home / "pictures"
        self.frontend = self.wt / FRONTEND
        self.frontend.mkdir(parents=True)
        self.out.mkdir()
        (self.frontend / "package.json").write_text("{}")
        self.secret = self.home / ".ssh" / "key"
        self.secret.parent.mkdir()
        self.secret.write_text("marker")
        probe = self.home / "tools" / "probe.py"
        probe.parent.mkdir()
        probe.write_text(PROBE)
        self.probe = probe
        git(self.wt, "init", "-q")
        self.commit()

    def commit(self):
        git(self.wt, "add", "-A")
        git(self.wt, "commit", "-qm", "code")

    def up(self, read=(), write=(), code=0, wt=None, python=sys.executable):
        asked = {"read": [str(p) for p in read], "write": [str(p) for p in write], "code": code}
        (self.out / "asked.json").write_text(json.dumps(asked))
        args = argparse.Namespace(wt=str(wt or self.wt), dir=str(self.out), python=str(python))
        if hasattr(ui_stack, "places"):
            assert ui_stack.up(args) == code
        else:
            # Before #3200, up launched the build without file limits. Exercise that old launch boundary so this
            # regression fails on the home-folder exposure instead of on the new start subcommand not existing.
            wrap = (ui_stack.sandbox_cmd() if os.path.exists("/usr/bin/sandbox-exec")
                    else ui_stack.private_hub_cmd(self.out))
            env = {**os.environ, "HOME": str(self.out / "home")}
            subprocess.run([*wrap, sys.executable, str(self.probe), "--dir", str(self.out)], cwd=self.wt, env=env,
                           check=True)
        return json.loads((self.out / "answer.json").read_text())


@pytest.fixture
def computer(tmp_path, monkeypatch):
    found = Computer(tmp_path.resolve())
    monkeypatch.setenv("HOME", str(found.home))
    monkeypatch.setattr(ui_stack, "__file__", str(found.probe))
    monkeypatch.setattr(ui_stack, "node_folder", lambda: "/usr/bin")
    return found


@needs_limits
def test_the_stack_cannot_read_the_home_folder_and_can_use_the_checkout(computer, monkeypatch):
    cert = computer.home / "company.pem"
    cert.write_text("certificate")
    monkeypatch.setenv("NODE_EXTRA_CA_CERTS", str(cert))
    monkeypatch.setenv("GH_TOKEN", "caller-secret")
    (computer.wt / "way-out").symlink_to(computer.secret.parent)
    computer.commit()

    answer = computer.up(
        read=[computer.secret, computer.secret.parent, computer.wt / "way-out" / "key", computer.frontend, cert],
        write=[computer.wt, computer.out, cert, computer.home / "tools"],
    )

    assert answer["read"] == {
        str(computer.secret): False,
        str(computer.secret.parent): False,
        str(computer.wt / "way-out" / "key"): False,
        str(computer.frontend): True,
        str(cert): True,
    }
    assert answer["write"][str(computer.wt)] and answer["write"][str(computer.out)]
    assert cert.read_text() == "certificate"
    assert not (computer.home / "tools" / "left-by-the-stack").exists()
    assert "caller-secret" not in answer["env"].values()
    assert answer["env"]["HOME"] == str(computer.out / "home")


@needs_limits
def test_the_git_folder_of_a_worktree_can_be_read_and_not_changed(computer):
    """A hook that the stack left there would run later, outside of the limits."""
    other = computer.home / "work" / "second"
    git(computer.wt, "worktree", "add", "-q", str(other))
    hooks, pointer = computer.wt / ".git" / "hooks", other / ".git"
    hooks.mkdir(exist_ok=True)
    before = pointer.read_text()

    answer = computer.up(read=[computer.wt / ".git" / "HEAD", computer.frontend], write=[hooks, pointer], wt=other)

    assert answer["read"] == {str(computer.wt / ".git" / "HEAD"): True, str(computer.frontend): False}
    assert answer["write"] == {str(hooks): False, str(pointer): False}
    assert pointer.read_text() == before


@needs_limits
def test_linked_frontend_packages_can_be_read_and_not_changed(computer):
    packages = computer.home / "cache" / "node_modules"
    packages.mkdir(parents=True)
    (packages / "vite").write_text("")
    (computer.frontend / "node_modules").symlink_to(packages)  # not in git: the person who set this up made it

    answer = computer.up(read=[computer.frontend / "node_modules", packages.parent / "other"], write=[packages])

    assert answer["listed"][str(computer.frontend / "node_modules")] == ["vite"]
    assert answer["write"] == {str(packages): False}


@needs_limits
def test_a_python_that_is_reached_through_a_link_starts(computer):
    """uv and mise link `3.14` to `3.14.7`, and a virtual environment remembers the link."""
    (computer.home / "pythons").mkdir()
    version = computer.home / "pythons" / "3"
    version.symlink_to(sys.base_prefix)
    base = version / "bin" / f"python{sys.version_info.major}.{sys.version_info.minor}"
    subprocess.run([base, "-m", "venv", "--without-pip", "--symlinks", computer.home / "venv"], check=True)

    answer = computer.up(read=[computer.secret], python=computer.home / "venv" / "bin" / "python")

    assert answer["read"] == {str(computer.secret): False}


def refused(computer, match, **changes):
    with pytest.raises(SystemExit, match=match):
        computer.up(**changes)
    assert not (computer.out / "answer.json").exists(), "a program of the checkout has started"


def test_a_package_link_that_came_with_the_code_stops_the_start(computer):
    packages = computer.home / ".ssh" / "node_modules"
    packages.mkdir()
    (computer.frontend / "node_modules").symlink_to(packages)
    computer.commit()
    refused(computer, "node_modules is a link that came with the code")


def test_a_package_link_to_another_kind_of_folder_stops_the_start(computer):
    (computer.frontend / "node_modules").symlink_to(computer.secret.parent)
    refused(computer, "does not lead to a folder named node_modules")


def test_a_frontend_folder_that_is_a_link_stops_the_start(computer):
    elsewhere = computer.home / "elsewhere"
    computer.frontend.rename(elsewhere)
    computer.frontend.symlink_to(elsewhere)
    computer.commit()
    refused(computer, "is behind a link that came with the code")


def test_a_folder_that_holds_the_home_folder_is_never_opened(computer):
    git(computer.home.parent, "init", "-q")
    (computer.home.parent / FRONTEND).mkdir(parents=True)
    refused(computer, "holds the home folder", wt=computer.home.parent)


@needs_limits
def test_a_start_that_fails_is_cleaned_up_from_outside(computer, monkeypatch):
    stopped = []
    monkeypatch.setattr(ui_stack, "down", lambda a: stopped.append(a.dir))
    computer.up(code=3)
    assert stopped == [str(computer.out)]


def test_a_scratch_home_does_not_uncover_the_real_one(tmp_path, monkeypatch):
    pwd = pytest.importorskip("pwd")
    monkeypatch.setenv("HOME", str(tmp_path))
    account = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
    assert set(ui_stack.real_homes()) == {tmp_path.resolve()} | ({account} if account.is_dir() else set())


@needs_limits
def test_temp_files_use_the_output_folder_when_tmpdir_is_inside_home(computer, monkeypatch):
    temp = computer.home / "tmp"
    temp.mkdir()
    marker = temp / "private-marker"
    marker.write_text("private")
    monkeypatch.setenv("TMPDIR", str(temp))

    answer = computer.up(read=[marker], write=[marker])

    assert answer["read"][str(marker)] is False
    assert answer["write"][str(marker)] is False
    assert answer["env"]["TMPDIR"] == str(computer.out / "tmp")
    assert (computer.out / "tmp").is_dir()


@needs_limits
def test_a_python_entry_link_inside_home_starts(computer):
    entry = computer.home / "bin" / "python3"  # on a Mac, /usr/bin/python3 starts the tool that its own name asks for
    entry.parent.mkdir()
    entry.symlink_to("/usr/bin/python3")

    answer = computer.up(read=[computer.secret], python=entry)

    assert answer["read"] == {str(computer.secret): False}
