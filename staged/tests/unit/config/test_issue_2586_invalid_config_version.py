"""Regression tests for invalid configuration version values."""

import json

import pytest

from kollabor_config.loader import ConfigLoader
from kollabor_config.manager import ConfigManager


def test_load_config_file_recovers_from_non_integer_version(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"_config_version": "broken", "theme": "dark"}))
    manager = ConfigManager(path)

    assert manager.load_config_file() == {}
    assert manager.config == {}


@pytest.mark.parametrize("version", [1.5, True, "1"])
def test_load_config_file_rejects_non_integer_json_version(tmp_path, version):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"_config_version": version, "theme": "dark"}))
    manager = ConfigManager(path)

    assert manager.load_config_file() == {}
    assert manager.config == {}


def test_config_loader_reports_non_integer_json_version(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"_config_version": 1.5, "probe_marker": True}))
    loader = ConfigLoader(ConfigManager(path), fast_mode=True)

    config = loader.load_complete_config()

    assert "probe_marker" not in config
    assert loader.config_load_status["explicit"] == "malformed"
    assert loader.config_load_error is not None
