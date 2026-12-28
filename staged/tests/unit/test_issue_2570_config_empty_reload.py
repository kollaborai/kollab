"""Regression tests for reloading empty configuration files."""

import json

from kollabor_config.manager import ConfigManager


def test_reloading_empty_config_clears_manager_and_saved_values(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"llm": {"provider": "openai"}}))
    manager = ConfigManager(path)

    assert manager.load_config_file() == {"llm": {"provider": "openai"}}
    path.write_text("{}")

    assert manager.load_config_file() == {}
    assert manager.config == {}
    assert manager.save_config_file(manager.config)
    assert json.loads(path.read_text()) == {}
