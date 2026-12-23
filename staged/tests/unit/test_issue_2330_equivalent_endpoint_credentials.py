"""Equivalent provider endpoints must keep their saved credentials."""

import kollabor_ai.profile_manager as profile_manager_module
from kollabor_ai.profile_manager import LLMProfile, ProfileManager


class _InMemoryProfileManager(ProfileManager):
    def update_profile(self, name, **kwargs):
        kwargs["save_to_config"] = False
        return super().update_profile(name, **kwargs)


def test_implicit_anthropic_default_to_explicit_default_keeps_saved_key(monkeypatch):
    monkeypatch.setattr(
        profile_manager_module, "get_global_config_path_candidates", lambda: []
    )
    manager = _InMemoryProfileManager()
    manager.add_profile(
        LLMProfile(
            name="Saved",
            provider="anthropic",
            model="claude-test",
            api_key="saved-key",
        )
    )

    manager.update_profile("Saved", base_url="https://api.anthropic.com/v1")

    assert manager.get_profile("Saved").get_api_key(migrate_plaintext=False) == "saved-key"
