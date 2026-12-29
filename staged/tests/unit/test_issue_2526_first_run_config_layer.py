"""A newly created config layer must not persist values from other layers."""

import json
from pathlib import Path

from kollabor_config.service import ConfigService


def _write_profile(path: Path, name: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "kollabor": {
                    "llm": {
                        "profiles": {
                            name: {"provider": "synthetic", "model": "test-model"}
                        }
                    }
                }
            }
        )
    )


def _profiles(config: dict) -> dict:
    return config.get("kollabor", {}).get("llm", {}).get("profiles", {})


def test_first_global_config_does_not_copy_project_layer(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = tmp_path / "project"
    global_path = home / ".kollab" / "config.json"
    _write_profile(project / ".kollab" / "config.json", "project-only")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(project)

    service = ConfigService(global_path, fast_mode=True)

    assert "project-only" in _profiles(service.config_manager.config)
    assert "project-only" not in _profiles(json.loads(global_path.read_text()))


def test_first_local_config_does_not_copy_global_layer(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = tmp_path / "project"
    global_path = home / ".kollab" / "config.json"
    local_path = project / ".kollab" / "config.json"
    _write_profile(global_path, "global-only")
    project.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(project)

    service = ConfigService(local_path, fast_mode=True)

    assert "global-only" in _profiles(service.config_manager.config)
    assert "global-only" not in _profiles(json.loads(local_path.read_text()))
