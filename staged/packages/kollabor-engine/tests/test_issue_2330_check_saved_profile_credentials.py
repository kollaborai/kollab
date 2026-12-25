"""Provider checks reuse credentials from the profile being edited (#2330)."""

import httpx
import pytest

from kollabor_ai import LLMProfile


@pytest.mark.asyncio
async def test_check_provider_uses_saved_key_when_editing_profile(monkeypatch):
    import kollabor_engine.routes.profiles as routes

    stored = LLMProfile(
        name="Stored Anthropic",
        provider="anthropic",
        model="claude-test",
        api_key="stored-secret",
    )

    class Manager:
        def get_profile(self, name):
            return stored if name == stored.name else None

    monkeypatch.setattr(routes, "_get_profile_manager", lambda: Manager())
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"data": [{"id": "claude-test"}]})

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
            name="Stored Anthropic",
            profile_name="Stored Anthropic",
            provider="anthropic",
            base_url="https://api.anthropic.com/v1",
        )
    )

    assert result["success"] is True
    assert requests[0].headers["x-api-key"] == "stored-secret"
