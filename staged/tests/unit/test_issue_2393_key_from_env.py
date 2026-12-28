"""Explicit environment-backed API keys for profiles (#2393)."""

import asyncio
import json

import kollabor_ai.api_communication_service as api_module
from kollabor_ai.profile_manager import LLMProfile, ProfileManager


def test_api_key_env_round_trip_and_strips_value(monkeypatch):
    profile = LLMProfile(name="Work Claude", provider="anthropic", api_key="old")
    profile.api_key_env = "CLAUDE_SECRET"
    monkeypatch.setenv("CLAUDE_SECRET", "  env-secret  ")
    assert profile.get_api_key() == "env-secret"
    restored = LLMProfile.from_dict("Work Claude", profile.to_dict())
    assert restored.api_key_env == "CLAUDE_SECRET"
    assert restored.get_api_key() == "env-secret"


def test_api_key_env_missing_or_empty_never_falls_back(monkeypatch):
    profile = LLMProfile(name="Work Claude", provider="anthropic", api_key="stored")
    profile.api_key_env = "CLAUDE_SECRET"
    monkeypatch.delenv("CLAUDE_SECRET", raising=False)
    monkeypatch.setenv("KOLLAB_API_KEY", "global")
    monkeypatch.setenv("KOLLAB_WORK_CLAUDE_API_KEY", "profile-fallback")
    assert profile.get_api_key() == ""
    monkeypatch.setenv("CLAUDE_SECRET", "  ")
    assert profile.get_api_key() == ""


def test_saving_api_key_env_profile_persists_name_and_no_key(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    manager = ProfileManager()
    profile = LLMProfile(name="Work Claude", provider="anthropic", model="claude", api_key="stored")
    profile.api_key_env = "CLAUDE_SECRET"
    assert manager.save_profile_values_to_config(profile)
    config_path = tmp_path / ".kollab" / "config.json"
    config = json.loads(config_path.read_text())
    saved = config["kollabor"]["llm"]["profiles"]["Work Claude"]
    assert saved["api_key_env"] == "CLAUDE_SECRET"
    assert "api_key" not in saved


def test_pasting_a_new_key_clears_the_rejected_key_mark(tmp_path, monkeypatch):
    """A key update alone still clears api_key_invalidated, as before #2393."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    manager = ProfileManager()
    profile = LLMProfile(name="Work Claude", provider="anthropic", model="claude", api_key="old")
    profile.api_key_invalidated = True
    manager._profiles["Work Claude"] = profile

    assert manager.update_profile("Work Claude", api_key="new-key")

    updated = manager._profiles["Work Claude"]
    assert updated.api_key_invalidated is False
    assert updated.get_api_key(migrate_plaintext=False) == "new-key"


def test_chat_reports_missing_environment_key_setup_message(monkeypatch):
    profile = LLMProfile(name="Work Claude", provider="anthropic", api_key="stored")
    profile.api_key_env = "TEAM_KEY"
    monkeypatch.delenv("TEAM_KEY", raising=False)

    service = api_module.APICommunicationService.__new__(
        api_module.APICommunicationService
    )
    service._profile = profile
    service._provider = None
    service._provider_error = None

    monkeypatch.setattr(
        api_module,
        "create_config_from_profile",
        lambda _: {"api_key": profile.get_api_key()},
    )

    class MissingKeyRegistry:
        @staticmethod
        async def get_provider(config):
            assert config["api_key"] == ""
            raise ValueError("API key is required")

    monkeypatch.setattr(api_module, "ProviderRegistry", MissingKeyRegistry)

    asyncio.run(service._initialize_provider())

    assert service.get_provider_error() == (
        "TEAM_KEY is not set on this computer. Set it and restart Kollab, "
        "or paste the key instead."
    )
