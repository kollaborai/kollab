"""A saved pick with no level is the model's own default, so it clears a level the profile configures (#2312).

No CLI flag can say "none" (--effort only takes a level), so the engine sets KOLLAB_LAUNCH_CLEAR_EFFORT for the
daemon it spawns. Driven through real TerminalLLMChat startup, as test_llm_launch_flags does."""

import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def start(tmp_path, monkeypatch, request, *, clear: bool, effort_flag=None, harness: bool = False):
    from kollabor import application as application_module
    from kollabor_config import config_utils

    project, home, global_config = tmp_path / "project", tmp_path / "home", tmp_path / "global"
    for folder in (project, home, global_config):
        folder.mkdir()
    profiles = {
        "ghost": {
            "provider": "custom",
            "model": "m-one",
            "api_key": "k",
            "base_url": "http://127.0.0.1:9/v1",
            "effort": "high",
        },
        "harness": {"provider": "acp", "command": ["/usr/bin/env"]},
    }
    (global_config / "config.json").write_text(
        json.dumps({"kollabor": {"llm": {"profiles": profiles, "default_profile": "ghost"}}})
    )
    registry = SimpleNamespace(
        get_merged_config=lambda: {}, list_plugins=lambda: [], instantiate_plugins=lambda *a, **k: {}
    )
    monkeypatch.chdir(project)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_NO_AUTO_DETECT", "1")
    for name in ("KOLLAB_ROOT_SOCKET", "KOLLAB_HUB_PROJECT_SCOPED"):
        monkeypatch.setenv(name, os.environ.get(name, ""))
    monkeypatch.delenv("KOLLAB_LAUNCH_CLEAR_EFFORT", raising=False)
    if clear:
        monkeypatch.setenv("KOLLAB_LAUNCH_CLEAR_EFFORT", "1")
    with patch.object(config_utils, "get_config_directory", return_value=global_config), patch.object(
        Path, "home", return_value=home
    ):
        app = application_module.TerminalLLMChat(
            args=SimpleNamespace(simple=True),
            profile_name="harness" if harness else "ghost",
            model_override=None if harness else "m-two",
            effort_override=effort_flag,
            plugin_registry=registry,
        )
    request.addfinalizer(lambda: asyncio.run(app.cleanup()))
    return app


def test_the_profiles_configured_level_stays_without_the_signal(tmp_path, monkeypatch, request):
    app = start(tmp_path, monkeypatch, request, clear=False)
    assert app.profile_manager.get_active_profile().effort == "high"


def test_the_signal_clears_the_level_at_launch_so_no_turn_runs_on_it(tmp_path, monkeypatch, request):
    app = start(tmp_path, monkeypatch, request, clear=True)
    assert app.profile_manager.get_active_profile().effort in ("", None)
    assert "KOLLAB_LAUNCH_CLEAR_EFFORT" not in os.environ  # spent, so a restart does not replay it


def test_an_explicit_level_beats_the_signal(tmp_path, monkeypatch, request):
    app = start(tmp_path, monkeypatch, request, clear=True, effort_flag="low")
    assert app.profile_manager.get_active_profile().effort == "low"


def test_a_harness_ignores_the_signal(tmp_path, monkeypatch, request):
    app = start(tmp_path, monkeypatch, request, clear=True, harness=True)  # no ValueError: it owns its level
    assert app.profile_manager.get_active_profile().provider == "acp"
