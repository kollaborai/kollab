"""The web UI recognizes the engine's "provider is unavailable" text (#3353).

The sentence is written for the terminal app and tells the reader to run /setup.
The web UI replaces it with its own words and a button, and finds it by this exact
text (packages/kollabor-webui/frontend/src/provider-readiness.ts). Change both together.
"""

import asyncio
import types

import pytest

from kollabor_ai.api_communication_service import APICommunicationService
from kollabor_ai.profile_manager import LLMProfile
from kollabor_ai.providers import ProviderError


def _error(name: str):
    service = types.SimpleNamespace(
        _profile=types.SimpleNamespace(name=name, get_provider=lambda: "auto")
    )
    return APICommunicationService._provider_unavailable_error(service)


def test_provider_unavailable_text_is_the_one_the_web_ui_replaces():
    error = _error("default")
    assert error.error_code == "provider_unavailable"
    assert str(error).endswith(
        "Provider for profile 'default' is unavailable. Check the profile "
        "configuration and run /setup to reinitialize it."
    )


def test_a_name_with_an_apostrophe_is_double_quoted():
    assert 'Provider for profile "what\'s new" is unavailable. ' in str(_error("what's new"))


def test_a_refused_request_is_remembered_until_a_provider_works(tmp_path, monkeypatch):
    """An agent moves a chat to another provider only after the chat has shown this text."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    config = types.SimpleNamespace(get=lambda _key, default=None: default)
    broken = LLMProfile.from_dict("work", {"provider": "anthropic", "model": "claude-opus-5-5"})  # no key
    fixed = LLMProfile.from_dict("work", {"provider": "custom", "model": "echo", "base_url": "http://127.0.0.1:9/v1"})
    seen = []

    async def run() -> None:
        service = APICommunicationService(config, tmp_path, broken)
        for profile, asks in ((broken, False), (broken, True), (broken, False), (fixed, False)):
            works = await service.reinitialize_provider(profile)
            if asks:
                with pytest.raises(ProviderError):
                    await service.call_llm([{"role": "user", "content": "hello"}])
            seen.append((works, service.refused_without_provider))

    asyncio.run(run())
    assert seen == [(False, False), (False, True), (False, True), (True, False)]


def test_a_provider_whose_setup_fails_halfway_does_not_count_as_one_that_works(tmp_path, monkeypatch):
    config = types.SimpleNamespace(get=lambda _key, default=None: default)
    profile = LLMProfile.from_dict("work", {"provider": "custom", "model": "echo", "base_url": "http://127.0.0.1:9/v1"})
    service = APICommunicationService(config, tmp_path, profile)
    service.refused_without_provider = True

    def no_folder():
        raise PermissionError("the folder for generated images")

    monkeypatch.setattr(service, "_configure_generated_image_store", no_folder)
    assert asyncio.run(service.reinitialize_provider(profile)) is False
    assert service.refused_without_provider
