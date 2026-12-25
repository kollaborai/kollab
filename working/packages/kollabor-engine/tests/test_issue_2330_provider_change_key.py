"""Changing a provider kind must not reuse its previous API key."""

import httpx
import pytest

import kollabor_ai.profile_manager as profile_manager_module
from kollabor_ai.profile_manager import LLMProfile, ProfileManager


@pytest.mark.asyncio
async def test_provider_change_does_not_send_previous_provider_key(monkeypatch):
    import kollabor_engine.routes.profiles as routes

    monkeypatch.setattr(
        profile_manager_module, "get_global_config_path_candidates", lambda: []
    )
    monkeypatch.setattr(
        profile_manager_module,
        "get_local_config_path_candidates",
        lambda project_path=None: [],
    )

    class InMemoryProfileManager(ProfileManager):
        def update_profile(self, name, **kwargs):
            kwargs["save_to_config"] = False
            return super().update_profile(name, **kwargs)

    manager = InMemoryProfileManager()
    manager.add_profile(
        LLMProfile(
            name="Saved",
            provider="anthropic",
            model="claude-test",
            api_key="old-anthropic-secret",
        )
    )
    monkeypatch.setattr(routes, "_get_profile_manager", lambda: manager)
    await routes.update_profile(
        "Saved", routes.UpdateProfileRequest(provider="openai", model="gpt-test")
    )

    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"data": [{"id": "gpt-test"}]})

    original_client = httpx.AsyncClient
    monkeypatch.setattr(
        routes.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(
            transport=httpx.MockTransport(handler), **kwargs
        ),
    )
    await routes.check_provider(
        routes.CreateProfileRequest(
            name="Saved", profile_name="Saved", provider="openai"
        )
    )

    assert requests[0].headers.get("Authorization") is None
