"""Failed reloads must discard settings from the previous file contents."""

from pathlib import Path

import pytest

from kollabor_config.manager import ConfigManager


@pytest.mark.parametrize("invalid", [b"{broken", b"\xff", b"[]", b"null"])
def test_invalid_reload_clears_settings_and_allows_recovery(tmp_path, invalid):
    path = tmp_path / "config.json"
    path.write_text('{"llm": {"model": "old-model"}}', encoding="utf-8")
    manager = ConfigManager(path)
    assert manager.load_config_file() == {"llm": {"model": "old-model"}}

    path.write_bytes(invalid)
    for _ in range(2):
        assert manager.load_config_file() == {}
        assert manager.config == {}
        assert manager.get("llm.model", "default") == "default"
        assert manager.save_config_file({"new": True}) is False
        assert path.read_bytes() == invalid

    path.write_text('{"llm": {"model": "new-model"}}', encoding="utf-8")
    assert manager.load_config_file() == {"llm": {"model": "new-model"}}
    assert manager.get("llm.model") == "new-model"


def test_unreadable_reload_clears_settings_and_refuses_save(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    original = b'{"model": "old-model"}'
    path.write_bytes(original)
    manager = ConfigManager(path)
    assert manager.load_config_file() == {"model": "old-model"}
    read_bytes = Path.read_bytes

    def unreadable(target):
        if target == path:
            raise PermissionError("unreadable")
        return read_bytes(target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", unreadable)
        assert manager.load_config_file() == {}
        assert manager.get("model") is None
        assert manager.config == {}

    assert manager.save_config_file({"model": "new"}) is False
    assert path.read_bytes() == original
    assert manager.load_config_file() == {"model": "old-model"}
