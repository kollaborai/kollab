"""Startup must not overwrite a server saved by another writer."""

import builtins
import json

from kollabor_config.config_utils import _initialize_mcp_directory


def test_initialization_preserves_settings_created_by_another_writer(tmp_path, monkeypatch):
    settings = tmp_path / "mcp" / "mcp_settings.json"
    expected = {"servers": {"fixture": {"type": "http", "url": "https://server.example/mcp"}}}
    real_open = builtins.open

    def racing_open(path, mode="r", *args, **kwargs):
        if str(path) == str(settings) and mode in {"w", "x"} and not settings.exists():
            settings.write_text(json.dumps(expected))
        return real_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", racing_open)
    _initialize_mcp_directory(tmp_path)
    assert json.loads(settings.read_text()) == expected
