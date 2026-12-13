"""Model Profile persistence failures return useful errors for issue #2813."""

from __future__ import annotations

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from kollabor_ai.profile_manager import LLMProfile

STORAGE_ERROR = (
    "Not enough disk space or storage quota to save configuration. "
    "Free space or increase the quota, then retry."
)


class _Config:
    def __init__(self, *, config_error=STORAGE_ERROR):
        self.config_error = config_error
        self.values = {
            "kollabor": {
                "llm": {
                    "loadouts": {
                        "Existing": {
                            "provider_profile": "primary",
                            "model": "old-model",
                            "effort": "",
                            "description": "",
                        }
                    },
                    "jobs": {
                        "default": {"use": "", "fallback": ""},
                        "voice": {"use": "", "fallback": ""},
                        "utility": {"use": "", "fallback": ""},
                    },
                }
            }
        }

    def get(self, path, default=None):
        node = self.values
        for segment in path.split("."):
            if not isinstance(node, dict) or segment not in node:
                return default
            node = node[segment]
        return node

    def get_config_error(self):
        return self.config_error

    def save_key(self, _path, _value, save_target=None):
        return False

    def save_keys(self, _changes, save_target=None):
        return False


class _Profiles:
    def get_profile(self, name):
        if name != "primary":
            return None
        return LLMProfile(
            name="primary", provider="openai", model="old-model", api_key="secret"
        )


@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    config = _Config()

    import kollabor_engine.routes.loadouts as loadout_routes
    import kollabor_engine.server as server
    from kollabor_engine.server import create_app

    monkeypatch.setattr(loadout_routes, "_get_config", lambda: config)
    monkeypatch.setattr(loadout_routes, "_get_profile_manager", _Profiles)
    monkeypatch.setattr(server, "_wire_voice", lambda _app, _port: None)
    app = create_app()
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client, config


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path", "payload", "fallback"),
    [
        (
            "post",
            "/loadouts",
            {"name": "New", "provider_profile": "primary", "model": "new-model"},
            "Could not save Profile",
        ),
        ("put", "/loadouts/Existing", {"model": "new-model"}, "Could not save Profile"),
        (
            "put",
            "/loadouts/Existing",
            {"new_name": "Renamed"},
            "Could not rename Profile",
        ),
        ("delete", "/loadouts/Existing", None, "Could not delete Profile"),
    ],
)
async def test_loadout_write_errors_return_config_error(
    api, method, path, payload, fallback
):
    client, _config = api

    response = (
        await getattr(client, method)(path, json=payload)
        if payload is not None
        else await getattr(client, method)(path)
    )

    assert response.status_code == 500
    assert response.json()["detail"] == STORAGE_ERROR
    assert fallback not in response.json()["detail"]


@pytest.mark.asyncio
async def test_loadout_write_error_uses_existing_fallback_when_config_has_no_error(api):
    client, config = api
    config.config_error = None

    response = await client.post(
        "/loadouts",
        json={"name": "New", "provider_profile": "primary", "model": "new-model"},
    )

    assert response.status_code == 500
    assert response.json()["detail"] == "Could not save Profile"
