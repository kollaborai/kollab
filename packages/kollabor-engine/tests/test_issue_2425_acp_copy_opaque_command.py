"""Copying a masked ACP command preserves the saved launch inputs."""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine.routes import profiles

from kollabor_ai import LLMProfile, ProfileManager


class _Manager(ProfileManager):
    def __init__(self):
        self._profiles = {
            "source": LLMProfile(
                name="source",
                provider="acp",
                command=("runner", "--config", "/private/config"),
            )
        }
        self._active_profile_name = "default"
        self._invalid_profile_errors = {}

    def save_profile_values_to_config(self, _profile, **_kwargs):
        return True


@pytest_asyncio.fixture
async def api(monkeypatch):
    from kollabor_engine.server import create_app

    manager = _Manager()
    monkeypatch.setattr(profiles, "_get_profile_manager", lambda: manager)
    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as client:
        yield client, manager


@pytest.mark.asyncio
async def test_copy_with_opaque_marker_preserves_saved_command(api):
    client, manager = api
    response = await client.post(
        "/profiles",
        json={
            "name": "copy",
            "copy_from": "source",
            "command": ["••••••••"],
        },
    )

    assert response.status_code == 201, response.text
    assert manager.get_profile("copy").command == (
        "runner",
        "--config",
        "/private/config",
    )
