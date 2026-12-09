"""Regression coverage for first-run saves to the requested config path (#2517)."""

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
