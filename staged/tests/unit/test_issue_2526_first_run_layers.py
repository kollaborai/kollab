"""A first run creates only its own file, with only its own layer (#2517, #2526)."""

import json
from pathlib import Path

from kollabor_config.service import ConfigService


def _file_state(root: Path) -> dict[Path, tuple[bytes, int]]:
    return {
        path: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in root.rglob("*")
        if path.is_file()
    }


def test_first_run_does_not_rewrite_local_config(
    tmp_path: Path, monkeypatch
) -> None:
    home = tmp_path / "home"
    project = tmp_path / "project"
    config_path = home / ".kollab" / "config.json"
    local_config = project / ".kollab" / "config.json"
    config_path.parent.mkdir(parents=True)
    local_config.parent.mkdir(parents=True)
    project.mkdir(exist_ok=True)
    config_lock = config_path.with_name(config_path.name + ".lock")
    config_lock.touch()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(project)

    original = json.dumps(
        {
            "kollabor": {
                "permissions": {"approval_mode": "ask"},
                "updates": {"check_enabled": True},
            }
        },
        indent=2,
    )
    local_config.write_text(original, encoding="utf-8")
    before = _file_state(tmp_path)

    ConfigService(config_path, None, fast_mode=True)

    after = _file_state(tmp_path)
    assert local_config.read_bytes() == original.encode()
    assert local_config.stat().st_mtime_ns == before[local_config][1]
    assert set(after) - set(before) == {config_path}
    assert all(
        before[path] == after[path]
        for path in before
        if path != config_path
    )
    assert config_path in after


def test_first_run_global_config_does_not_copy_project_config(
    tmp_path: Path, monkeypatch
) -> None:
    home = tmp_path / "home"
    project = tmp_path / "project"
    config_path = home / ".kollab" / "config.json"
    local_config = project / ".kollab" / "config.json"
    local_config.parent.mkdir(parents=True)
    project.mkdir(exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(project)
    local_config.write_text(
        json.dumps(
            {
                "kollabor": {
                    "llm": {
                        "profiles": {
                            "project-only": {"provider": "openai", "api_key": "fake-project-key"}
                        }
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    service = ConfigService(config_path, None, fast_mode=True)

    written = config_path.read_text(encoding="utf-8")
    assert "project-only" not in written
    assert "fake-project-key" not in written
    assert service.get("kollabor.llm.profiles.project-only") == {
        "provider": "openai",
        "api_key": "fake-project-key",
    }


def test_first_run_local_config_does_not_copy_global_config(
    tmp_path: Path, monkeypatch
) -> None:
    home = tmp_path / "home"
    project = tmp_path / "project"
    config_path = project / ".kollab" / "config.json"
    global_config = home / ".kollab" / "config.json"
    global_config.parent.mkdir(parents=True)
    project.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(project)
    global_config.write_text(
        json.dumps(
            {
                "kollabor": {
                    "llm": {
                        "profiles": {
                            "global-only": {"provider": "openai", "api_key": "fake-global-key"}
                        }
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    service = ConfigService(config_path, None, fast_mode=True)

    written = config_path.read_text(encoding="utf-8")
    assert "global-only" not in written
    assert "fake-global-key" not in written
    assert service.get("kollabor.llm.profiles.global-only") == {
        "provider": "openai",
        "api_key": "fake-global-key",
    }
