"""Regression coverage for reloading a deleted configuration file."""

import json

from kollabor_config.manager import ConfigManager


def test_deleted_config_reload_clears_values_and_allows_recreation(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"provider": "stale", "nested": {"value": "old"}}))
    manager = ConfigManager(path)
    assert manager.load_config_file()["provider"] == "stale"
    assert manager.get("nested.value") == "old"

    path.unlink()
    for _ in range(2):
        assert manager.load_config_file() == {}
        assert manager.get("provider", "default") == "default"
        assert manager.get("nested.value") is None

    path.write_text(json.dumps({"provider": "new"}))
    assert manager.load_config_file() == {"provider": "new"}
    assert manager.get("provider") == "new"
