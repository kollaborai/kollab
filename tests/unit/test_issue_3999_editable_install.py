"""An editable install of the web UI package runs no frontend build (#3999)."""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def hook(tmp_path, monkeypatch):
    """The build hook on a package with frontend source, and the list of commands that it runs."""
    interface = types.ModuleType("hatchling.builders.hooks.plugin.interface")
    interface.BuildHookInterface = type("BuildHookInterface", (), {})
    monkeypatch.setitem(sys.modules, interface.__name__, interface)
    monkeypatch.delenv("KOLLAB_FRONTEND_DIST", raising=False)
    spec = importlib.util.spec_from_file_location("hook_3999", ROOT / "packages/kollabor-webui/hatch_build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package.json").write_text("{}")
    instance = module.CustomBuildHook()
    instance.root, instance.target_name = str(tmp_path), "wheel"
    monkeypatch.setattr(module.shutil, "which", lambda name: f"/usr/bin/{name}")
    ran = []

    def run(command, _cwd):
        ran.append(command[1])
        if "--outDir" in command:
            dist = Path(command[-1])
            dist.mkdir()
            (dist / "index.html").write_text("built")

    instance._run = run
    return instance, ran


def test_an_editable_install_builds_nothing(hook):
    instance, ran = hook
    build_data = {}
    instance.initialize("editable", build_data)
    instance.finalize("editable", build_data, "")
    assert ran == []
    assert build_data == {}


def test_a_wheel_still_carries_the_built_web_ui(hook):
    instance, ran = hook
    build_data = {}
    instance.initialize("standard", build_data)
    assert ran == ["install", "run"]
    assert list(build_data["force_include"].values()) == ["kollabor_webui/static/assistant"]
    instance.finalize("standard", build_data, "")
