"""The UI review stack keeps the settings its web UI needs to log in and the welcome screens off the page (#3160)."""

from __future__ import annotations

import argparse
import importlib.util
import re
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
    monkeypatch.setattr(ui_stack, "sweep", lambda folder: [])
    ui_stack.down(argparse.Namespace(dir=str(stack)))
    assert not hub.exists()


def test_the_stack_fails_when_its_demo_session_does_not_open(
    tmp_path, monkeypatch, capsys
):
    """A page without a session keeps Settings closed, and a review then blames the PR for it."""

    def built(cmd, **_):
        dist = Path(cmd[-1])
        dist.mkdir()
        (dist / "index.html").write_text("<head></head>")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def refused(*_):
        raise OSError("daemon failed to start")

    stopped = []
    monkeypatch.setattr(ui_stack.subprocess, "run", built)
    monkeypatch.setattr(
        ui_stack.subprocess, "Popen", lambda *_, **__: argparse.Namespace(pid=0)
    )
    monkeypatch.setattr(ui_stack, "private_hub_cmd", lambda _: [])
    monkeypatch.setattr(ui_stack, "match_bundle_version", lambda _: None)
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
    monkeypatch.setattr(ui_stack, "demo_session", refused)
    monkeypatch.setattr(ui_stack, "down", lambda a: stopped.append(a.dir))
    stack = tmp_path / "stack"

    rc = ui_stack.up(
        argparse.Namespace(wt=str(REPO), dir=str(stack), python=sys.executable)
    )

    assert rc == 3
    assert "no demo session" in capsys.readouterr().out
    assert "daemon failed to start" in (stack / "demo.log").read_text()
    assert stopped == [str(stack)]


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


def test_bundle_stamp_does_not_overwrite_a_dirty_frontend_manifest(tmp_path):
    manifest = tmp_path / ui_stack.STAMPED
    engine = tmp_path / "packages/kollabor-engine/pyproject.toml"
    manifest.parent.mkdir(parents=True)
    engine.parent.mkdir(parents=True)
    manifest.write_text('{"version":"1.0.0"}\n')
    engine.write_text('version = "1.0.0"\n')
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "Probe"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "probe@example.invalid"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", ui_stack.STAMPED, str(engine.relative_to(tmp_path))], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-qm", "initial"], check=True)
    manifest.write_text('{"version":"1.0.0","user_setting":true}\n')

    assert ui_stack.match_bundle_version(tmp_path) is None
    assert '"user_setting":true' in manifest.read_text()


def test_private_hub_command_unshares_user_namespace(tmp_path, monkeypatch):
    calls = []

    def successful_probe(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(ui_stack.shutil, "which", lambda name: "/usr/bin/bwrap")
    monkeypatch.setattr(ui_stack.subprocess, "run", successful_probe)
    monkeypatch.setattr(Path, "mkdir", lambda *args, **kwargs: None)

    command = ui_stack.private_hub_cmd(tmp_path)

    assert calls[0][1] == "--unshare-user"
    assert command[1] == "--unshare-user"
