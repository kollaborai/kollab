"""A selected team loadout is applied as the session's provider/model pair."""

from types import SimpleNamespace

import pytest
from kollabor_engine import server
from kollabor_engine.routes import teams as teams_routes

pytest_plugins = ("test_issue_2339_member_profiles",)


@pytest.mark.asyncio
async def test_team_loadout_activates_provider_profile_with_model_and_effort(
    team_client, monkeypatch
):
    client, _hub, folder, _active_profiles, _fail_apply = team_client
    activate_calls = []
    get_registry = server.get_session_registry

    class Loadouts:
        def __init__(self, _profile_manager, config=None):
            pass

        def get(self, name):
            if name == "Opus Max":
                return SimpleNamespace(
                    name=name,
                    provider_profile="provider",
                    model="gpt-test",
                    effort="high",
                )
            return None

    class State:
        async def set_active_profile(self, name, *, model=None, effort=None):
            activate_calls.append((name, model, effort))
            if name != "provider":
                raise ValueError(f"profile not found: {name}")

    class Session:
        state = State()

    def get_registry_with_real_profile_contract():
        registry = get_registry()
        return SimpleNamespace(
            get=lambda session_id: Session() if registry.get(session_id) else None
        )

    monkeypatch.setattr(teams_routes, "LoadoutManager", Loadouts)
    monkeypatch.setattr(server, "get_session_registry", get_registry_with_real_profile_contract)
    response = await client.post(
        "/teams/crew/launch",
        json={"workspace": folder, "member_profiles": {"member": "Opus Max"}},
    )

    assert response.status_code == 200
    body = response.json()
    assert "member" in body["started"]
    assert activate_calls == [("provider", "gpt-test", "high")]
    assert not any("member" in note and "Opus Max" in note for note in body.get("notes", []))
