import json
from pathlib import Path

from kollabor_config.service import ConfigService


def test_missing_local_config_preserves_inherited_global_value(
    tmp_path: Path, monkeypatch
):
    home = tmp_path / "home"
    project = tmp_path / "project"
    global_path = home / ".kollab" / "config.json"
    local_path = project / ".kollab" / "config.json"
    global_path.parent.mkdir(parents=True)
    project.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(project)
    global_path.write_text(
        json.dumps({"kollabor": {"updates": {"check_enabled": False}}}),
        encoding="utf-8",
    )

    service = ConfigService(local_path, None, fast_mode=True)

    assert service.get("kollabor.updates.check_enabled") is False
    local_config = json.loads(local_path.read_text(encoding="utf-8"))
    assert (
        "kollabor" not in local_config
        or "updates" not in local_config["kollabor"]
        or "check_enabled" not in local_config["kollabor"]["updates"]
    )
