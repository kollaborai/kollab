"""The UI review stack keeps the settings its web UI needs to log in and the welcome screens off the page (#3160)."""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import re
import signal
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "readme_shots" / "ui_stack.py"
SPEC = importlib.util.spec_from_file_location("ui_stack", SCRIPT)
ui_stack = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = ui_stack
SPEC.loader.exec_module(ui_stack)


def test_stack_env_runs_engine_and_web_in_the_dev_channel_with_a_scratch_home(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("GH_TOKEN", "must-not-reach-the-stack")
    home = tmp_path / "home"
    home.mkdir()
    env = ui_stack.stack_env(home, REPO)
    assert (
        env["KOLLAB_RUNTIME_CHANNEL"] == "dev"
    )  # the web UI reads the state folder the engine writes
    assert env["HOME"] == str(home)
    assert env["KOLLAB_NO_KEYRING"] == "1"
    assert env["KOLLAB_HUB_SOLO"] == "1"
    assert "GH_TOKEN" not in env


def test_no_key_or_real_folder_of_the_caller_reaches_the_stack(tmp_path, monkeypatch):
    for name in (
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "MISE_GITHUB_TOKEN",
        "A_NEW_KEY",
    ):
        monkeypatch.setenv(name, "caller-secret")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "real-data"))
    monkeypatch.setenv("MISE_CONFIG_DIR", str(tmp_path / "config-that-may-hold-keys"))
    monkeypatch.setenv("LC_ALL", "C.UTF-8")
    home = tmp_path / "home"
    home.mkdir()
    env = ui_stack.stack_env(home, REPO)
    assert "caller-secret" not in env.values()
    assert "XDG_DATA_HOME" not in env
    assert [name for name in env if name.startswith("MISE_")] == []
    assert env["LC_ALL"] == "C.UTF-8"
    assert env["PATH"]


def test_down_leaves_a_process_alone_that_got_a_saved_number(tmp_path, monkeypatch):
    (tmp_path / "stack.json").write_text(json.dumps({"pids": [4242, 4343]}))
    listing = f"4242 vim /srv/notes.txt\n4343 python -c serve HOME={tmp_path}/home\n"
    signals = _fake_processes(monkeypatch, listing)
    ui_stack.down(argparse.Namespace(dir=str(tmp_path)))
    assert (4343, signal.SIGTERM) in signals and (4343, signal.SIGKILL) in signals
    assert [pid for pid, _ in signals if pid != 4343] == []


def test_down_stops_only_processes_of_the_stacks_own_home(tmp_path, monkeypatch):
    """A wrong --dir, such as the caller's home, must not stop every program that has a file open there."""
    listing = (
        f"51 vim {tmp_path}/notes.txt\n52 python x HOME={tmp_path}\n"
        f"53 viewer {tmp_path}/home/shot.png\n54 kollab HOME={tmp_path}/home/.kollab-dev\n"
    )
    signals = _fake_processes(monkeypatch, listing)
    ui_stack.down(argparse.Namespace(dir=str(tmp_path)))
    assert {pid for pid, _ in signals} == {54}


def _fake_processes(monkeypatch, listing):
    """Stand in for `ps`, and record every signal instead of sending it."""
    signals = []
    monkeypatch.setenv("HOME", "/nonexistent")
    monkeypatch.setattr(
        ui_stack.subprocess,
        "run",
        lambda cmd, **_: subprocess.CompletedProcess(cmd, 0, listing, ""),
    )
    monkeypatch.setattr(ui_stack, "PROC", Path("/nonexistent"), raising=False)
    monkeypatch.setattr(ui_stack.time, "sleep", lambda _: None)
    monkeypatch.setattr(ui_stack.os, "getpgid", lambda pid: pid)
    monkeypatch.setattr(
        ui_stack.os, "killpg", lambda pid, sig: signals.append((pid, sig))
    )
    monkeypatch.setattr(
        ui_stack.os, "kill", lambda pid, sig: signals.append((pid, sig))
    )
    return signals


def test_skip_welcome_seeds_setup_guide_and_whats_new_before_the_app_loads(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html><head></head><body></body></html>")
    ui_stack.skip_welcome(dist)
    seed = (dist / "assets" / "ui-stack-seed.js").read_text()
    assert "kollab.setup-guide.v1" in seed
    assert "kollab.whats-new.v1" in seed
    assert (
        '<head><script src="/assets/ui-stack-seed.js"></script>'
        in (dist / "index.html").read_text()
    )


@pytest.mark.parametrize(
    "model", ["setup/guide-model.ts", "whats-new/whats-new-model.ts"]
)
def test_the_seed_uses_the_storage_key_the_app_reads(tmp_path, model):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<head></head>")
    ui_stack.skip_welcome(dist)
    source = (REPO / "packages/kollabor-webui/frontend/src" / model).read_text()
    key = re.search(r'STORAGE_KEY = "([^"]+)"', source).group(1)
    assert f"'{key}'" in (dist / "assets" / "ui-stack-seed.js").read_text()


def test_private_hub_refuses_to_run_without_bubblewrap(tmp_path, monkeypatch):
    monkeypatch.setattr(ui_stack.shutil, "which", lambda name: None)
    with pytest.raises(SystemExit, match="bwrap is missing"):
        ui_stack.private_hub_cmd(tmp_path)


def test_private_hub_refuses_when_bubblewrap_cannot_start(tmp_path, monkeypatch):
    monkeypatch.setattr(ui_stack.shutil, "which", lambda name: "/usr/bin/bwrap")
    failed = subprocess.CompletedProcess(
        ["bwrap"], 1, "", "setting up uid map: Permission denied"
    )
    monkeypatch.setattr(ui_stack.subprocess, "run", lambda *args, **kwargs: failed)
    with pytest.raises(SystemExit, match="cannot start"):
        ui_stack.private_hub_cmd(tmp_path)


def test_the_hub_folder_is_outside_the_stack_folder_and_down_removes_it(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    stack = tmp_path / "stack"
    hub = ui_stack.hub_dir(stack)
    assert not hub.is_relative_to(stack)
    hub.mkdir(parents=True)
    monkeypatch.setattr(ui_stack, "stack_pids", lambda folder: [])
    ui_stack.down(argparse.Namespace(dir=str(stack)))
    assert not hub.exists()


def _answers(monkeypatch, *codes):
    """Let the engine answer the session request with these codes, one per try. 200 opens the session."""
    asked = []

    def urlopen(request, timeout):
        code = codes[len(asked)]
        asked.append(code)
        if code == 200:
            return io.BytesIO(b'{"name": "alpha"}')
        raise ui_stack.urllib.error.HTTPError(
            request.full_url, code, "no", {}, io.BytesIO(b"daemon failed to start: ")
        )

    monkeypatch.setattr(ui_stack.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(ui_stack.time, "sleep", lambda _: None)
    return asked


def _demo_home(tmp_path):
    state = tmp_path / "home" / ".kollab-dev" / ".kollab"
    state.mkdir(parents=True)
    (state / "engine.token").write_text("token")
    return tmp_path / "home"


def test_a_demo_session_that_starts_too_slowly_is_tried_again(tmp_path, monkeypatch):
    """On a busy host the engine can give up on an agent that is still starting."""
    asked = _answers(monkeypatch, 503, 503, 200)
    note = ui_stack.demo_session(_demo_home(tmp_path), 7500, dict(ui_stack.os.environ))
    assert note.startswith("session alpha open")
    assert asked == [503, 503, 200]


@pytest.mark.parametrize("codes", [(503, 503, 503), (401,)])
def test_a_demo_session_that_cannot_start_still_fails(tmp_path, monkeypatch, codes):
    asked = _answers(monkeypatch, *codes)
    with pytest.raises(ui_stack.urllib.error.HTTPError) as failed:
        ui_stack.demo_session(_demo_home(tmp_path), 7500, dict(ui_stack.os.environ))
    assert failed.value.code == codes[-1]
    assert b"daemon failed to start" in failed.value.read()
    assert asked == list(codes)


def _fake_boot(monkeypatch, demo_session):
    """Let `up` run without a build, a server or a network."""

    def built(cmd, **_):
        if "start" in cmd:  # `up` runs the rest of itself inside the file limits
            args = argparse.Namespace(wt=cmd[-5], dir=cmd[-3], python=cmd[-1])
            return subprocess.CompletedProcess(cmd, ui_stack.start(args))
        dist = Path(cmd[-1])
        dist.mkdir()
        (dist / "index.html").write_text("<head></head>")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    stopped = []
    monkeypatch.setattr(ui_stack.subprocess, "run", built)
    monkeypatch.setattr(
        ui_stack.subprocess, "Popen", lambda *_, **__: argparse.Namespace(pid=0)
    )
    monkeypatch.setattr(ui_stack, "places", lambda *_: [])
    monkeypatch.setattr(ui_stack, "private_hub_cmd", lambda *_, **__: [])
    monkeypatch.setattr(ui_stack, "sandbox_cmd", lambda **_: [])
    monkeypatch.setattr(ui_stack, "node_folder", lambda: "/usr/bin", raising=False)
    monkeypatch.setattr(ui_stack, "free_port", lambda: 7500)
    monkeypatch.setattr(ui_stack.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        ui_stack.socket,
        "create_connection",
        lambda *_, **__: argparse.Namespace(close=lambda: None),
    )
    monkeypatch.setattr(
        ui_stack.urllib.request,
        "urlopen",
        lambda *_, **__: argparse.Namespace(status=200),
    )
    monkeypatch.setattr(ui_stack, "demo_session", demo_session)
    monkeypatch.setattr(ui_stack, "down", lambda a: stopped.append(a.dir))
    return stopped


def test_the_stack_fails_when_its_demo_session_does_not_open(
    tmp_path, monkeypatch, capsys
):
    """A page without a session keeps Settings closed, and a review then blames the PR for it."""

    def refused(*_):
        raise OSError("daemon failed to start")

    stopped = _fake_boot(monkeypatch, refused)
    monkeypatch.setattr(ui_stack, "match_bundle_version", lambda _: None)
    stack = tmp_path / "stack"

    rc = ui_stack.up(
        argparse.Namespace(wt=str(REPO), dir=str(stack), python=sys.executable)
    )

    assert rc == 3
    assert "no demo session" in capsys.readouterr().out
    assert "daemon failed to start" in (stack / "demo.log").read_text()
    assert stopped == [str(stack)]


def test_the_build_keeps_unsaved_edits_in_the_frontend_manifest(tmp_path, monkeypatch):
    """`up` writes a version into package.json for the build, then puts back what was there, not the committed text."""
    _fake_boot(monkeypatch, lambda *_: "session open")
    worktree = tmp_path / "worktree"
    manifest = worktree / ui_stack.STAMPED
    manifest.parent.mkdir(parents=True)
    edited = '{"version": "1.0.0",\n   "my_unsaved_edit": true}\n'
    manifest.write_text(edited)
    during_build = []

    def stamp(wt):
        manifest.write_text('{"version": "1.0.0+abcdef12"}\n')
        during_build.append(manifest.read_text())
        return "1.0.0+abcdef12"

    monkeypatch.setattr(ui_stack, "match_bundle_version", stamp)
    fake_build = ui_stack.subprocess.run

    def run(cmd, **kwargs):
        if cmd[0] == "git":  # a committed version without the edit
            manifest.write_text('{"version": "1.0.0"}\n')
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return fake_build(cmd, **kwargs)

    monkeypatch.setattr(ui_stack.subprocess, "run", run)
    rc = ui_stack.up(
        argparse.Namespace(
            wt=str(worktree), dir=str(tmp_path / "stack"), python=sys.executable
        )
    )
    assert rc == 0
    assert during_build
    assert manifest.read_text() == edited


def test_the_stack_engine_gives_a_new_agent_three_minutes_to_start(monkeypatch):
    from kollabor_engine import daemon_pool

    started = []
    monkeypatch.setattr(
        daemon_pool, "SPAWN_TIMEOUT_SECONDS", daemon_pool.SPAWN_TIMEOUT_SECONDS
    )
    monkeypatch.setattr("runpy.run_module", lambda name, **_: started.append(name))
    exec(ui_stack.START_ENGINE, {})
    assert daemon_pool.SPAWN_TIMEOUT_SECONDS == 180.0
    assert started == ["kollabor_engine"]
