"""Regression tests for inheriting only Git author identity into agent sandboxes."""

import json
import sys
from pathlib import Path

import pytest

from kollabor_agent import os_sandbox


def _stub_git(tmp_path: Path, monkeypatch, *, fail: bool = False) -> Path:
    git = tmp_path / "git"
    log = tmp_path / "git-config-argv.jsonl"
    git.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "args = sys.argv[1:]\n"
        "with open(os.environ['GIT_STUB_LOG'], 'a', encoding='utf-8') as out:\n"
        "    out.write(json.dumps(args) + '\\n')\n"
        "if os.environ.get('GIT_STUB_FAIL') == '1':\n"
        "    raise SystemExit(1)\n"
        "if args == ['config', '--global', '--get', 'user.name']:\n"
        "    print('Sandbox Author')\n"
        "elif args == ['config', '--global', '--get', 'user.email']:\n"
        "    print('sandbox@example.invalid')\n"
        "else:\n"
        "    raise SystemExit(2)\n",
        encoding="utf-8",
    )
    git.chmod(0o755)
    monkeypatch.setenv("GIT_STUB_LOG", str(log))
    if fail:
        monkeypatch.setenv("GIT_STUB_FAIL", "1")
    else:
        monkeypatch.delenv("GIT_STUB_FAIL", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    return log


def _sandbox_for_platform(monkeypatch, tmp_path: Path, system: str):
    home = tmp_path / "home"
    run_folder = tmp_path / "run"
    home.mkdir()
    run_folder.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.setattr(os_sandbox.platform, "system", lambda: system)

    if system == "Linux":
        monkeypatch.setattr(
            os_sandbox.shutil,
            "which",
            lambda name: "/usr/bin/bwrap" if name == "bwrap" else None,
        )
    else:
        scratch = tmp_path / "scratch"
        scratch.mkdir()
        monkeypatch.setattr(
            os_sandbox.shutil,
            "which",
            lambda name: "/usr/bin/sandbox-exec" if name == "sandbox-exec" else None,
        )
        monkeypatch.setattr(os_sandbox, "_new_scratch", lambda: scratch)

    return home, run_folder


@pytest.mark.parametrize("system", ["Linux", "Darwin"])
def test_sandbox_paths_pass_global_name_and_email_as_git_identity(
    tmp_path, monkeypatch, system
):
    log = _stub_git(tmp_path, monkeypatch)
    _, run_folder = _sandbox_for_platform(monkeypatch, tmp_path, system)

    _, sandbox_env = os_sandbox.sandbox_argv(
        ["git", "commit", "-m", "test"],
        run_folder,
        {"HOME": str(tmp_path / "home")},
    )

    assert sandbox_env["GIT_AUTHOR_NAME"] == "Sandbox Author"
    assert sandbox_env["GIT_COMMITTER_NAME"] == "Sandbox Author"
    assert sandbox_env["GIT_AUTHOR_EMAIL"] == "sandbox@example.invalid"
    assert sandbox_env["GIT_COMMITTER_EMAIL"] == "sandbox@example.invalid"
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert calls == [
        ["config", "--global", "--get", "user.name"],
        ["config", "--global", "--get", "user.email"],
    ]


@pytest.mark.parametrize("system", ["Linux", "Darwin"])
def test_sandbox_preserves_caller_git_identity_values(
    tmp_path, monkeypatch, system
):
    log = _stub_git(tmp_path, monkeypatch)
    _, run_folder = _sandbox_for_platform(monkeypatch, tmp_path, system)
    env = {
        "HOME": str(tmp_path / "home"),
        "GIT_AUTHOR_NAME": "Explicit Author",
        "GIT_COMMITTER_EMAIL": "explicit@example.invalid",
    }

    _, sandbox_env = os_sandbox.sandbox_argv(
        ["git", "commit", "-m", "test"], run_folder, env
    )

    assert sandbox_env["GIT_AUTHOR_NAME"] == "Explicit Author"
    assert sandbox_env["GIT_COMMITTER_NAME"] == "Sandbox Author"
    assert sandbox_env["GIT_AUTHOR_EMAIL"] == "sandbox@example.invalid"
    assert sandbox_env["GIT_COMMITTER_EMAIL"] == "explicit@example.invalid"
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert calls == [
        ["config", "--global", "--get", "user.name"],
        ["config", "--global", "--get", "user.email"],
    ]


@pytest.mark.parametrize("system", ["Linux", "Darwin"])
def test_sandbox_ignores_git_identity_lookup_failures(
    tmp_path, monkeypatch, system
):
    log = _stub_git(tmp_path, monkeypatch, fail=True)
    _, run_folder = _sandbox_for_platform(monkeypatch, tmp_path, system)

    _, sandbox_env = os_sandbox.sandbox_argv(
        ["git", "commit", "-m", "test"],
        run_folder,
        {"HOME": str(tmp_path / "home")},
    )

    assert not any(name.startswith("GIT_AUTHOR_") for name in sandbox_env)
    assert not any(name.startswith("GIT_COMMITTER_") for name in sandbox_env)
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert calls == [
        ["config", "--global", "--get", "user.name"],
        ["config", "--global", "--get", "user.email"],
    ]
