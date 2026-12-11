"""API contract for explicitly environment backed provider keys (#2393)."""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine.routes.profiles import CreateProfileRequest, UpdateProfileRequest

from kollabor_ai import LLMProfile, ProfileManager


class _Manager(ProfileManager):
    def __init__(self):
        self._profiles = {"edit-me": LLMProfile(name="edit-me", provider="openai", model="gpt-4", api_key="stored-key")}
        self._active_profile_name = "other"
        self._invalid_profile_errors = {}

    def save_profile_values_to_config(self, profile, *args, **kwargs):
        return True


@pytest_asyncio.fixture
async def client(monkeypatch):
    import kollabor_engine.routes.profiles as routes
    from kollabor_engine.server import create_app
    manager = _Manager()
    monkeypatch.setattr(routes, "_get_profile_manager", lambda: manager)
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as api:
        yield api, manager


def test_create_and_update_accept_variable_name_and_reject_invalid_name():
    assert CreateProfileRequest(name="x", api_key_env="CLAUDE_KEY").api_key_env == "CLAUDE_KEY"
    assert UpdateProfileRequest(api_key_env="CLAUDE_KEY").api_key_env == "CLAUDE_KEY"


def test_empty_update_value_is_supported_to_clear_environment_selection():
    assert UpdateProfileRequest(api_key_env="").api_key_env == ""


@pytest.mark.asyncio
async def test_create_and_update_return_variable_name_without_key_and_clear(client):
    api, manager = client
    created = await api.post(
        "/profiles",
        json={
            "name": "new", "provider": "openai", "model": "gpt-4",
            "api_key": "secret", "api_key_env": "OPENAI_TEST_KEY",
        },
    )
    assert created.status_code == 201
    assert created.json()["api_key_env"] == "OPENAI_TEST_KEY"
    assert "api_key" not in created.json()
    assert "secret" not in created.text
    updated = await api.put("/profiles/edit-me", json={"api_key_env": "OPENAI_TEST_KEY"})
    assert updated.status_code == 200
    assert updated.json()["api_key_env"] == "OPENAI_TEST_KEY"
    assert "api_key" not in updated.json()
    assert manager.get_profile("edit-me").api_key == ""
    cleared = await api.put("/profiles/edit-me", json={"api_key_env": ""})
    assert cleared.status_code == 200
    assert cleared.json().get("api_key_env", "") == ""


@pytest.mark.asyncio
async def test_route_rejects_invalid_variable_name(client):
    api, _ = client
    response = await api.post(
        "/profiles",
        json={"name": "new", "provider": "openai", "model": "gpt-4", "api_key_env": "9BAD"},
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_check_reports_missing_selected_environment_variable(client):
    api, _ = client
    response = await api.post(
        "/profiles/check",
        json={"name": "new", "provider": "openai", "model": "gpt-4", "api_key_env": "MISSING_OPENAI_KEY"},
    )
    assert response.status_code == 200
    assert response.json()["message"] == (
        "MISSING_OPENAI_KEY is not set on this computer. Set it and restart Kollab, "
        "or paste the key instead."
    )
