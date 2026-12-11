"""Explicit environment-backed API keys for profiles (#2393)."""

import json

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
