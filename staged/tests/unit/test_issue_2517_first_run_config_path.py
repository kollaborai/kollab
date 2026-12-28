import json

from kollabor_config.service import ConfigService


def test_first_run_for_missing_config_path_leaves_local_config_untouched(
    tmp_path, monkeypatch
):
    home = tmp_path / "home"
    project = tmp_path / "project"
    local_config = project / ".kollab" / "config.json"
    global_config = home / ".kollab" / "config.json"
    local_config.parent.mkdir(parents=True)
    global_config.parent.mkdir(parents=True)
    local_contents = json.dumps(
        {
            "kollabor": {
                "permissions": {"approval_mode": "approve"},
                "updates": {"check_enabled": True},
            }
        },
        indent=2,
    ).encode()
    local_config.write_bytes(local_contents)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(project)

    ConfigService(global_config, fast_mode=True)

    assert global_config.is_file()
    assert local_config.read_bytes() == local_contents
