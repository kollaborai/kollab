"""Workspace-scoped migration coverage for issue #2250."""

from __future__ import annotations

import json

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from kollabor_ai import LLMProfile, ProfileManager


class _Manager(ProfileManager):
    """A saved Profile used by the workspace's legacy Default selection."""

    def __init__(self):
        self._profiles = {
            "oauth": LLMProfile(
                name="oauth", provider="openai_responses", model="gpt-5.6", effort="high"
            ),
        }
        self._active_profile_name = "oauth"
        self._invalid_profile_errors = {}


@pytest_asyncio.fixture
async def engine(tmp_path, monkeypatch):
    home = tmp_path / "home"
    engine_folder = tmp_path / "engine"
    workspace = home / "workspace"
    home.mkdir()
    engine_folder.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    monkeypatch.chdir(engine_folder)

    config_path = workspace / ".kollab" / "config.json"
    config_path.parent.mkdir()
    config_path.write_text(
        json.dumps(
            {
                "kollabor": {
                    "llm": {
                        "loadouts": {
                            "luna-max": {
                                "provider_profile": "oauth",
                                "model": "gpt-6-luna",
                                "effort": "max",
                            }
                        },
                        "default_loadout": {"name": "luna-max", "level": "local"},
                    }
                }
            }
        )
    )

    import kollabor_engine.routes.profiles as profile_routes
    import kollabor_engine.server as server
    from kollabor_engine.server import create_app

    manager = _Manager()
    monkeypatch.setattr(profile_routes, "_folder_profile_manager", lambda _workspace: manager)
    monkeypatch.setattr(server, "_wire_voice", lambda _app, _port: None)
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, workspace, config_path


@pytest.mark.asyncio
async def test_profiles_migrates_the_requested_workspace_before_reading_default(engine):
    client, workspace, config_path = engine

    first = await client.get("/profiles", params={"workspace": str(workspace)})

    assert first.status_code == 200
    assert first.json()["default_loadout"] == {
        "name": "luna-max",
        "profile": "oauth",
        "provider": "openai_responses",
        "model": "gpt-6-luna",
        "effort": "max",
    }
    migrated = json.loads(config_path.read_text())
    assert migrated["kollabor"]["llm"]["jobs"]["default"]["use"] == "luna-max"
    assert "default_loadout" not in migrated["kollabor"]["llm"]
    backup = config_path.with_name(config_path.name + ".bak-1667")
    assert backup.exists()

    before_second_call = config_path.read_bytes()
    second = await client.get("/profiles", params={"workspace": str(workspace)})

    assert second.status_code == 200
    assert second.json()["default_loadout"] == first.json()["default_loadout"]
    assert config_path.read_bytes() == before_second_call
    assert backup.read_bytes() != b""
