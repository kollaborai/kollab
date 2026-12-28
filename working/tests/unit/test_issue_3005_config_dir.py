"""The global configuration root and engine token share the same override."""

import pytest
from kollabor_engine import auth
from kollabor_paths import get_config_directory


@pytest.mark.parametrize("channel", ["stable", "dev"])
def test_config_override_tracks_engine_token_after_import(monkeypatch, tmp_path, channel):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", channel)
    monkeypatch.setenv("KOLLAB_RUNTIME_ORIGINAL_HOME", str(tmp_path))
    for value, expected in [
        ("  ~/配置 folder  ", tmp_path / "配置 folder"),
        (str(tmp_path / "another"), tmp_path / "another"),
    ]:
        monkeypatch.setenv("KOLLAB_CONFIG_DIR", value)
        assert get_config_directory() == expected
        token = auth.generate_token()
        assert (expected / "engine.token").read_text() == token


@pytest.mark.parametrize("value", [None, "", "  "])
@pytest.mark.parametrize("channel", ["stable", "dev"])
def test_blank_override_uses_channel_default(monkeypatch, tmp_path, value, channel):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_RUNTIME_ORIGINAL_HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", channel)
    if value is None:
        monkeypatch.delenv("KOLLAB_CONFIG_DIR", raising=False)
    else:
        monkeypatch.setenv("KOLLAB_CONFIG_DIR", value)
    expected = tmp_path / (".kollab-dev/.kollab" if channel == "dev" else ".kollab")
    assert get_config_directory() == expected
    assert auth._token_file() == expected / "engine.token"
