"""An inherited preparation marker cannot authorize dev isolation (#1447)."""

from kollabor_config import config_utils


def test_inherited_marker_does_not_select_the_stable_config_root(monkeypatch, tmp_path):
    home = tmp_path / "stable-home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")
    monkeypatch.setenv("KOLLAB_RUNTIME_ENV_PREPARED", "1")
    monkeypatch.delenv("KOLLAB_RUNTIME_ORIGINAL_HOME", raising=False)

    assert config_utils.get_config_directory() == home / ".kollab-dev" / ".kollab"


def test_inherited_marker_does_not_authorize_stable_provider_credentials(
    monkeypatch, tmp_path
):
    home = tmp_path / "stable-home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")
    monkeypatch.setenv("KOLLAB_RUNTIME_ENV_PREPARED", "1")
    monkeypatch.delenv("KOLLAB_RUNTIME_ORIGINAL_HOME", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "stable-key")
    monkeypatch.delenv("KOLLAB_DEV_OPENAI_API_KEY", raising=False)

    config_utils.prepare_runtime_environment()

    assert config_utils.get_provider_env_value("OPENAI_API_KEY") is None
