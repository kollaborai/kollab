import logging

import kollabor_ai.profile_manager as profile_manager


def test_keyring_lookup_failure_does_not_log_reference(monkeypatch, caplog):
    reference = "password-bearing-reference"
    profile = profile_manager.LLMProfile(
        name="primary",
        provider="openai",
        api_key=f"{profile_manager.KEYRING_SENTINEL_PREFIX}{reference}",
    )
    monkeypatch.setattr(profile, "_get_env_value", lambda _field: None)
    monkeypatch.setattr(profile, "_get_global_env_value", lambda _field: None)
    monkeypatch.setattr(profile_manager, "_keyring_get", lambda _key: None)
    caplog.set_level(logging.WARNING, logger=profile_manager.__name__)

    assert profile.get_api_key() == ""

    assert "sentinel found but keyring lookup failed" in caplog.text
    assert reference not in caplog.text
