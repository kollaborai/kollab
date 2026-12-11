"""Per-member Profile selection when launching a team (#2339)."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine import server
from kollabor_engine.server import create_app  # type: ignore[import-not-found]
from test_rosters_routes import FakeHub, teams_routes

import kollabor_ai


@pytest_asyncio.fixture
async def team_client(tmp_path, monkeypatch):
    project = tmp_path / "project"
    (project / ".kollab" / "teams").mkdir(parents=True)
    (project / ".kollab" / "teams" / "crew.json").write_text(
        json.dumps(
            {
                "name": "crew",
                "lead": "lead",
                "members": [
                    {"persona": {"name": "lead", "agent": "coder", "profile": "saved-lead"}},
                    {"persona": {"name": "member", "agent": "research", "profile": "saved-member"}},
                ],
            }
        )
    )
    fake = FakeHub(str(project))
    monkeypatch.setattr(teams_routes, "_bridge", fake)
    monkeypatch.setattr(teams_routes, "create_session", fake.create_session)

    class State:
        def __init__(self, session_id):
            self.session_id = session_id

        async def set_active_profile(self, name, *, model=None, effort=None):
            active_profiles.append((self.session_id, name, model, effort))
            if name == fail_apply[0]:
                raise RuntimeError("apply failed")

    class Session:
        def __init__(self, session_id):
            self.state = State(session_id)

    active_profiles = []
    fail_apply = [None]
    sessions = {}

    async def create_session(body, request):
        result = await fake.create_session(body, request)
        sessions[result["session_id"]] = Session(result["session_id"])
        return result

    monkeypatch.setattr(teams_routes, "create_session", create_session)
    monkeypatch.setattr(server, "get_session_registry", lambda: SimpleNamespace(get=sessions.get))

    class Profiles:
        def __init__(self, local_folder=None):
            self.local_folder = local_folder
            self.active_profile_name = "active"

        def get_profile(self, name):
            return object() if name in {
                "active", "saved-lead", "saved-member", "team", "override", "provider"
            } else None

    monkeypatch.setattr(kollabor_ai, "ProfileManager", Profiles)
    class Loadouts:
        def __init__(self, profile_manager, config=None):
            self.profile_manager = profile_manager
            self.config = config

        def get(self, name):
            return (
                SimpleNamespace(
                    name=name,
                    provider_profile="provider",
                    model="gpt-test",
                    effort="high",
                )
                if name == "Opus Max"
                else None
            )

    monkeypatch.setattr(teams_routes, "LoadoutManager", Loadouts, raising=False)
    monkeypatch.setattr(teams_routes, "_get_config", lambda: object(), raising=False)
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:
        yield client, fake, str(project), active_profiles, fail_apply


@pytest.mark.asyncio
async def test_member_profile_precedence_and_empty_value_uses_saved_profile(team_client):
    client, hub, folder, _active_profiles, _fail_apply = team_client
    response = await client.post(
        "/teams/crew/launch",
        json={
            "workspace": folder,
            "profile": "team",
            "member_profiles": {"lead": "override", "member": ""},
        },
    )

    assert response.status_code == 200
    assert [call.profile for call in hub.calls] == ["override", "saved-member"]


@pytest.mark.asyncio
async def test_unknown_member_profile_key_is_rejected_before_any_member_starts(team_client):
    client, hub, folder, _active_profiles, _fail_apply = team_client
    response = await client.post(
        "/teams/crew/launch",
        json={"workspace": folder, "member_profiles": {"ghost": "team"}},
    )

    assert response.status_code == 400
    assert "ghost" in response.text
    assert hub.calls == []


@pytest.mark.asyncio
async def test_unknown_profile_is_rejected_before_any_member_starts(team_client):
    client, hub, folder, _active_profiles, _fail_apply = team_client
    response = await client.post(
        "/teams/crew/launch",
        json={"workspace": folder, "member_profiles": {"member": "missing-profile"}},
    )

    assert response.status_code == 400
    assert "missing-profile" in response.text
    assert hub.calls == []


@pytest.mark.asyncio
async def test_member_profile_loadout_starts_provider_then_applies_loadout(team_client):
    client, hub, folder, active_profiles, _fail_apply = team_client
    response = await client.post(
        "/teams/crew/launch",
        json={"workspace": folder, "member_profiles": {"member": "Opus Max"}},
    )

    assert response.status_code == 200
    member_call = next(call for call in hub.calls if call.identity == "member")
    assert member_call.profile == "provider"
    assert ("s-2", "provider", "gpt-test", "high") in active_profiles


@pytest.mark.asyncio
async def test_team_profile_loadout_starts_every_member_on_provider_then_applies_it(team_client):
    client, hub, folder, active_profiles, _fail_apply = team_client
    response = await client.post(
        "/teams/crew/launch", json={"workspace": folder, "profile": "Opus Max"}
    )

    assert response.status_code == 200
    assert [call.profile for call in hub.calls] == ["provider", "provider"]
    assert active_profiles == [
        ("s-1", "provider", "gpt-test", "high"),
        ("s-2", "provider", "gpt-test", "high"),
    ]


@pytest.mark.asyncio
async def test_unknown_team_profile_goes_to_each_member_session(team_client):
    """A shared profile the engine cannot resolve is not refused up front: each member's
    session start gets it and reports a failure for that member, as before #2339."""
    client, hub, folder, _active_profiles, _fail_apply = team_client
    response = await client.post(
        "/teams/crew/launch",
        json={"workspace": folder, "profile": "missing-profile"},
    )

    assert response.status_code == 200
    assert [call.profile for call in hub.calls] == ["missing-profile", "missing-profile"]


@pytest.mark.asyncio
async def test_stale_saved_profile_does_not_block_the_other_members(team_client):
    client, hub, folder, _active_profiles, _fail_apply = team_client
    (Path(folder) / ".kollab" / "teams" / "stale.json").write_text(
        json.dumps(
            {
                "name": "stale",
                "lead": "lead",
                "members": [
                    {"persona": {"name": "lead", "agent": "coder", "profile": "deleted-profile"}},
                    {"persona": {"name": "member", "agent": "research", "profile": "saved-member"}},
                ],
            }
        )
    )
    response = await client.post("/teams/stale/launch", json={"workspace": folder})

    assert response.status_code == 200
    started_on = {call.identity.split("/")[-1]: call.profile for call in hub.calls}
    assert started_on == {"lead": "deleted-profile", "member": "saved-member"}


@pytest.mark.asyncio
async def test_failed_loadout_apply_adds_note_and_keeps_member_started(team_client):
    client, hub, folder, _active_profiles, fail_apply = team_client
    fail_apply[0] = "provider"
    response = await client.post(
        "/teams/crew/launch",
        json={"workspace": folder, "member_profiles": {"member": "Opus Max"}},
    )

    assert response.status_code == 200
    body = response.json()
    assert "member" in body["started"]
    assert any("member" in note and "Opus Max" in note and "apply failed" in note for note in body["notes"])
