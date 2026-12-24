"""Saved-profile checks resolve keyring-backed credentials (#2330)."""

import httpx
import pytest

import kollabor_ai.profile_manager as profile_manager_module
from kollabor_ai.profile_manager import LLMProfile, ProfileManager


@pytest.mark.asyncio
async def test_check_provider_resolves_saved_keyring_credential(monkeypatch):
    import kollabor_engine.routes.profiles as routes

    monkeypatch.setattr(
        profile_manager_module, "_keyring_get", lambda _key_name: "actual-secret"
    )
    manager = ProfileManager.__new__(ProfileManager)
    manager._profiles = {
        "Saved": LLMProfile(
            name="Saved",
            provider="openai",
            model="gpt-test",
            api_key="secret:keyring:Saved",
        )
    }
    monkeypatch.setattr(routes, "_get_profile_manager", lambda: manager)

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
    result = await routes.check_provider(
        routes.CreateProfileRequest(
            name="Saved",
            profile_name="Saved",
            provider="openai",
            base_url="https://api.openai.com/v1",
        )
    )

    assert result["success"] is True
    assert requests[0].headers["Authorization"] == "Bearer actual-secret"
