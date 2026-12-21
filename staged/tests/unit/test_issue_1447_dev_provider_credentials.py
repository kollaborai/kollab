"""Dev channel provider authentication must be explicitly provisioned (#1447)."""

import asyncio

from kollabor_ai.providers.security import APIKeyLoader


def test_dev_provider_loader_ignores_stable_environment_credentials(monkeypatch):
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")
    monkeypatch.setenv("OPENAI_API_KEY", "stable-key")
    monkeypatch.delenv("KOLLAB_DEV_OPENAI_API_KEY", raising=False)

    result = asyncio.run(APIKeyLoader().load_api_key({"name": "openai"}, "openai"))

    assert result is None


def test_dev_provider_loader_accepts_explicit_dev_credential(monkeypatch):
    monkeypatch.setenv("KOLLAB_RUNTIME_CHANNEL", "dev")
    monkeypatch.setenv("OPENAI_API_KEY", "stable-key")
    monkeypatch.setenv("KOLLAB_DEV_OPENAI_API_KEY", "dev-key")

    result = asyncio.run(APIKeyLoader().load_api_key({"name": "openai"}, "openai"))

    assert result == "dev-key"
