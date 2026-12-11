"""Regression tests for invalid configuration version values."""

import json

from kollabor_config.manager import ConfigManager


def test_load_config_file_recovers_from_non_integer_version(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"_config_version": "broken", "theme": "dark"}))
    manager = ConfigManager(path)

    assert manager.load_config_file() == {}
    assert manager.config == {}
