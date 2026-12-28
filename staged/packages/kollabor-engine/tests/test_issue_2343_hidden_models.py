"""A provider's hidden models on the /profiles API (#2343)."""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from kollabor_ai import LLMProfile, ProfileManager


class _Manager(ProfileManager):
    """Use real profile mutation logic without writing a user's config."""

    def __init__(self):
        self._profiles = {
            "local": LLMProfile(
                name="local", provider="custom", model="qwen3-32b", base_url="http://localhost:1234/v1"
            ),
        }
        self._active_profile_name = "local"
        self._invalid_profile_errors = {}

    def save_profile_values_to_config(self, profile, **_kwargs):
        return True


@pytest_asyncio.fixture
async def api(monkeypatch):
    import kollabor_engine.routes.profiles as profile_routes
    from kollabor_engine.server import create_app

    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    manager = _Manager()
    monkeypatch.setattr(profile_routes, "_get_profile_manager", lambda: manager)
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:
        yield client, manager


@pytest.mark.asyncio
async def test_create_update_and_clear_hidden_models(api):
    client, manager = api
    created = await client.post(
        "/profiles",
        json={
            "name": "lm", "provider": "custom", "base_url": "http://localhost:1234/v1",
            "model": "qwen3-32b", "hidden_models": ["llama-4-scout"],
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["hidden_models"] == ["llama-4-scout"]
    assert manager.get_profile("lm").hidden_models == ("llama-4-scout",)

    updated = await client.put("/profiles/local", json={"hidden_models": ["nomic-embed-text", "llama-4-scout"]})
    assert updated.status_code == 200, updated.text
    assert updated.json()["hidden_models"] == ["nomic-embed-text", "llama-4-scout"]

    cleared = await client.put("/profiles/local", json={"hidden_models": []})
    assert cleared.status_code == 200, cleared.text
    assert "hidden_models" not in cleared.json()
    assert manager.get_profile("local").hidden_models == ()


@pytest.mark.asyncio
async def test_hidden_models_must_be_model_names(api):
    client, manager = api
    response = await client.put("/profiles/local", json={"hidden_models": [""]})
    assert response.status_code == 422
    assert manager.get_profile("local").hidden_models == ()
