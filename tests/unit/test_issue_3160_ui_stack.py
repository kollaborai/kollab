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
