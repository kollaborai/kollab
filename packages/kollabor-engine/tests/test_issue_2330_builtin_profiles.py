from __future__ import annotations

import httpx
import pytest

from kollabor_ai import LLMProfile


@pytest.mark.asyncio
async def test_profiles_identifies_engine_builtins_and_auto_detected_profiles(monkeypatch):
    import kollabor_engine.routes.profiles as routes

    class Manager:
        DEFAULT_PROFILES = {"default": {}}
        active_profile_name = "env-auto"
        is_auto_detected = True

        def list_profiles(self):
            return [
                LLMProfile(name="default", provider="auto"),
                LLMProfile(name="env-auto", provider="openrouter"),
                LLMProfile(name="Added By User", provider="openai"),
            ]

        def get_invalid_profiles(self):
            return {}

    monkeypatch.setattr(routes, "_folder_profile_manager", lambda _workspace: Manager())
    monkeypatch.setattr(routes, "_default_loadout", lambda *_args: None)

    response = await routes.list_profiles()

    assert [profile["is_builtin"] for profile in response["profiles"]] == [True, True, False]


@pytest.mark.asyncio
async def test_custom_provider_check_returns_models_without_persisting(monkeypatch):
    import kollabor_engine.routes.profiles as routes

    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"data": [{"id": "qwen3-32b"}, {"id": "llama-3.3"}]})

    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        routes.httpx,
        "AsyncClient",
        lambda **kwargs: async_client(
            transport=httpx.MockTransport(handler), **kwargs
        ),
    )
    result = await routes.check_provider(routes.CreateProfileRequest(
        name="Local Models",
        provider="custom",
        base_url="http://127.0.0.1:1234/v1",
        api_key="local-secret",
    ))

    assert result == {
        "success": True,
        "message": "Endpoint is reachable.",
        "models": ["qwen3-32b", "llama-3.3"],
    }
    assert calls[0].url.path == "/v1/models"
    assert calls[0].headers["authorization"] == "Bearer local-secret"


@pytest.mark.asyncio
async def test_custom_provider_check_reports_endpoint_http_errors(monkeypatch):
    import kollabor_engine.routes.profiles as routes

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, request=request)

    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        routes.httpx,
        "AsyncClient",
        lambda **kwargs: async_client(
            transport=httpx.MockTransport(handler), **kwargs
        ),
    )
    result = await routes.check_provider(routes.CreateProfileRequest(
        name="Offline",
        provider="custom",
        base_url="http://127.0.0.1:9/v1",
    ))

    assert result == {
        "success": False,
        "message": "Endpoint returned HTTP 503.",
        "models": [],
    }
