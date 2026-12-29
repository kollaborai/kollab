"""Keep the existing positional ProfileManager.create_profile contract (#2393)."""

from kollabor_ai.profile_manager import ProfileManager


def test_create_profile_keeps_save_to_config_as_last_existing_positional_option(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    manager = ProfileManager()

    profile = manager.create_profile(
        "Positional",
        "",
        "model",
        None,
        0.7,
        None,
        "openai",
        True,
        "",
        0,
        True,
        True,
    )

    assert profile is not None
    assert profile.api_key_env == ""
    assert profile.get_api_key() == ""
    assert (tmp_path / ".kollab" / "config.json").exists()
