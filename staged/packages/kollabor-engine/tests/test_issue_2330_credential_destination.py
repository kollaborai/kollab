"""A saved credential must not follow a profile to a new destination."""

import httpx
import pytest

import kollabor_ai.profile_manager as profile_manager_module
from kollabor_ai.profile_manager import LLMProfile, ProfileManager


class _InMemoryProfileManager(ProfileManager):
    def update_profile(self, name, **kwargs):
        kwargs["save_to_config"] = False
        return super().update_profile(name, **kwargs)


async def _checked_authorization(monkeypatch, manager, body):
    import kollabor_engine.routes.profiles as routes

    monkeypatch.setattr(routes, "_get_profile_manager", lambda: manager)
    seen = []

    def handler(request):
        seen.append(request.headers.get("Authorization"))
        return httpx.Response(200, json={"data": []})

    original_client = httpx.AsyncClient
    monkeypatch.setattr(
        routes.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(
            transport=httpx.MockTransport(handler), **kwargs
        ),
    )
    await routes.check_provider(body)
    return seen[0]


@pytest.mark.asyncio
async def test_endpoint_change_does_not_send_the_saved_key_to_the_new_endpoint(monkeypatch):
    import kollabor_engine.routes.profiles as routes

    monkeypatch.setattr(
        profile_manager_module, "get_global_config_path_candidates", lambda: []
    )
    manager = _InMemoryProfileManager()
    manager.add_profile(
        LLMProfile(
            name="Saved",
            provider="openai",
            model="gpt-test",
            base_url="https://old.example/v1",
            api_key="old-endpoint-secret",
        )
    )
    monkeypatch.setattr(routes, "_get_profile_manager", lambda: manager)
    await routes.update_profile(
        "Saved",
        routes.UpdateProfileRequest(base_url="https://new.example/v1"),
    )
    profile_data = manager.get_profile("Saved").to_dict()
    manager = _InMemoryProfileManager()
    manager.add_profile(LLMProfile.from_dict("Saved", profile_data))

    authorization = await _checked_authorization(
        monkeypatch,
        manager,
        routes.CreateProfileRequest(
            name="Saved",
            profile_name="Saved",
            provider="openai",
            base_url="https://new.example/v1",
        ),
    )

    assert authorization is None


@pytest.mark.asyncio
async def test_provider_change_does_not_send_the_profile_environment_key(monkeypatch):
    import kollabor_engine.routes.profiles as routes

    monkeypatch.setattr(
        profile_manager_module, "get_global_config_path_candidates", lambda: []
    )
    monkeypatch.setattr(
        profile_manager_module,
        "get_local_config_path_candidates",
        lambda project_path=None: [],
    )
    monkeypatch.setenv("KOLLAB_SAVED_API_KEY", "old-provider-secret")
    manager = _InMemoryProfileManager()
    manager.add_profile(
        LLMProfile(
            name="Saved",
            provider="anthropic",
            model="claude-test",
            api_key_from_env=True,
        )
    )
    monkeypatch.setattr(routes, "_get_profile_manager", lambda: manager)
    await routes.update_profile(
        "Saved",
        routes.UpdateProfileRequest(provider="openai", model="gpt-test"),
    )
    profile_data = manager.get_profile("Saved").to_dict()
    manager = _InMemoryProfileManager()
    manager.add_profile(LLMProfile.from_dict("Saved", profile_data))

    authorization = await _checked_authorization(
        monkeypatch,
        manager,
        routes.CreateProfileRequest(
            name="Saved",
            profile_name="Saved",
            provider="openai",
            base_url="https://api.openai.com/v1",
        ),
    )

    assert authorization is None
