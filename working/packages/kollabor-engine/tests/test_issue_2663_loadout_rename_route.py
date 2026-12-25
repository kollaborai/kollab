"""PUT /loadouts/{name} renames a Profile for issue #2663."""

from __future__ import annotations

from copy import deepcopy

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from kollabor_ai.profile_manager import LLMProfile


class _Config:
    def __init__(self, values):
        self.values = deepcopy(values)

    def get(self, path, default=None):
        node = self.values
        for segment in path.split("."):
            if not isinstance(node, dict) or segment not in node:
                return default
            node = node[segment]
        return node

    def save_keys(self, changes, save_target=None):
        for path, value in changes.items():
            node = self.values
            segments = path.split(".")
            for segment in segments[:-1]:
                node = node.setdefault(segment, {})
            node[segments[-1]] = value
        return True

    def save_key(self, path, value, save_target=None):
        return self.save_keys({path: value}, save_target=save_target)


class _Profiles:
    def __init__(self):
        self.profiles = {
            "primary": LLMProfile(
                name="primary", provider="openai", model="gpt-primary", api_key="secret"
            ),
        }

    def get_profile(self, name):
        return self.profiles.get(name)

    def list_profiles(self):
        return list(self.profiles.values())


def _saved_loadout(model):
    return {
        "provider_profile": "primary",
        "model": model,
        "effort": "",
        "description": "",
    }


@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    config = _Config({"kollabor": {"llm": {
        "loadouts": {"Fast": _saved_loadout("gpt-fast"), "Keep": _saved_loadout("gpt-keep")},
        "jobs": {
            "default": {"use": "Fast", "fallback": ""},
            "voice": {"use": "", "fallback": "Fast"},
            "utility": {"use": "Keep", "fallback": ""},
        },
    }}})
    profiles = _Profiles()

    import kollabor_engine.routes.loadouts as loadout_routes
    import kollabor_engine.server as server
    from kollabor_engine.server import create_app

    monkeypatch.setattr(loadout_routes, "_get_config", lambda: config)
    monkeypatch.setattr(loadout_routes, "_get_profile_manager", lambda: profiles)
    monkeypatch.setattr(server, "_wire_voice", lambda _app, _port: None)
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, config


@pytest.mark.asyncio
async def test_put_new_name_renames_the_profile_and_repoints_its_jobs(api):
    client, config = api

    response = await client.put("/loadouts/Fast", json={"new_name": "gpt-5.6-luna", "model": "gpt-next"})

    assert response.status_code == 200
    assert response.json()["name"] == "gpt-5.6-luna"
    assert response.json()["model"] == "gpt-next"
    llm = config.values["kollabor"]["llm"]
    assert set(llm["loadouts"]) == {"gpt-5.6-luna", "Keep"}
    assert llm["jobs"]["default"]["use"] == "gpt-5.6-luna"
    assert llm["jobs"]["voice"]["fallback"] == "gpt-5.6-luna"


@pytest.mark.asyncio
async def test_put_new_name_already_taken_is_409_and_changes_nothing(api):
    client, config = api
    before = deepcopy(config.values)

    response = await client.put("/loadouts/Fast", json={"new_name": "Keep"})

    assert response.status_code == 409
    assert config.values == before


@pytest.mark.asyncio
async def test_put_missing_profile_is_404(api):
    client, _config = api

    response = await client.put("/loadouts/Nope", json={"new_name": "Fresh"})

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_put_blank_new_name_is_400_and_changes_nothing(api):
    client, config = api
    before = deepcopy(config.values)

    response = await client.put("/loadouts/Fast", json={"new_name": "   "})

    assert response.status_code == 400
    assert config.values == before
