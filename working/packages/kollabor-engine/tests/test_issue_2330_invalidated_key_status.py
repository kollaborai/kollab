"""A credential invalidated by a destination change is not configured for that profile."""

from kollabor_engine.server import _profile_has_configured_api_credentials

from kollabor_ai.profile_manager import LLMProfile, ProfileManager


def test_destination_change_hides_old_profile_environment_key(monkeypatch):
    monkeypatch.setenv("KOLLAB_SAVED_API_KEY", "old-destination-secret")
    profile = LLMProfile(
        name="Saved", provider="anthropic", model="claude-test", api_key_from_env=True
    )
    manager = ProfileManager.__new__(ProfileManager)
    manager._profiles = {"Saved": profile}

    manager.update_profile(
        "Saved", provider="openai", model="gpt-test", save_to_config=False
    )

    assert profile.api_key_invalidated is True
    assert profile.get_api_key() == ""
    assert _profile_has_configured_api_credentials(profile) is False
