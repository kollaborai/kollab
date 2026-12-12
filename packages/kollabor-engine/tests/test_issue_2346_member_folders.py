"""Per-member working folders when launching a team (#2346)."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine import server
from kollabor_engine.server import create_app  # type: ignore[import-not-found]
from test_rosters_routes import FakeHub, teams_routes
from plugins.hub import project_scope

import kollabor_ai


@pytest_asyncio.fixture
async def team_client(tmp_path, monkeypatch):
    project = tmp_path / "project"
    outside_repo = tmp_path / "member-workspace"
    (project / ".kollab" / "teams").mkdir(parents=True)
    outside_repo.mkdir()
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
    spawn_requests = []

    async def fake_spawn(body, request):
        spawn_requests.append(body)
        return {"session_id": f"s-{len(spawn_requests)}", "identity": body.identity}

    monkeypatch.setattr(teams_routes, "create_session", fake_spawn)
    monkeypatch.setattr(project_scope, "resolve_project_root", lambda folder: Path(project))

    class Profiles:
        def __init__(self, local_folder=None):
            self.local_folder = local_folder
            self.active_profile_name = "active"

        def get_profile(self, name):
            return object() if name in {"active", "saved-lead", "saved-member"} else None

    monkeypatch.setattr(kollabor_ai, "ProfileManager", Profiles)
    monkeypatch.setattr(teams_routes, "_get_config", lambda: object(), raising=False)
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:
        yield client, fake, str(project), str(outside_repo), spawn_requests


@pytest.mark.asyncio
async def test_member_folder_reaches_session_workspace_and_team_root_reaches_its_spawn(team_client):
    client, _hub, team_folder, member_folder, spawn_requests = team_client
    response = await client.post(
        "/teams/crew/launch",
        json={"workspace": team_folder, "member_folders": {"member": member_folder}},
    )

    assert response.status_code == 200
    member = next(call for call in spawn_requests if call.identity.endswith("/member"))
    assert member.workspace == member_folder
    assert member.hub_project_root == team_folder
    lead = next(call for call in spawn_requests if call.identity.endswith("/lead"))
    assert lead.workspace == team_folder
    assert lead.hub_project_root is None


@pytest.mark.asyncio
async def test_unknown_member_folder_key_is_rejected_before_any_member_starts(team_client):
    client, _hub, team_folder, member_folder, spawn_requests = team_client
    response = await client.post(
        "/teams/crew/launch",
        json={"workspace": team_folder, "member_folders": {"ghost": member_folder}},
    )

    assert response.status_code == 400
    assert "ghost" in response.text
    assert spawn_requests == []


@pytest.mark.asyncio
async def test_bad_member_folder_returns_400_through_folder_validator(team_client, monkeypatch):
    client, _hub, team_folder, _member_folder, spawn_requests = team_client
    checked = []
    original = teams_routes.folder_or_400

    def record_folder(path):
        checked.append(path)
        if path == "/not/a/folder":
            raise ValueError("folder refused")
        return original(path)

    monkeypatch.setattr(teams_routes, "folder_or_400", record_folder)
    response = await client.post(
        "/teams/crew/launch",
        json={"workspace": team_folder, "member_folders": {"member": "/not/a/folder"}},
    )

    assert response.status_code == 400
    assert "/not/a/folder" in checked
    assert spawn_requests == []


@pytest.mark.asyncio
async def test_members_without_folder_entry_use_the_team_folder(team_client):
    client, _hub, team_folder, member_folder, spawn_requests = team_client
    response = await client.post(
        "/teams/crew/launch",
        json={"workspace": team_folder, "member_folders": {"lead": member_folder}},
    )

    assert response.status_code == 200
    member = next(call for call in spawn_requests if call.identity.endswith("/member"))
    assert member.workspace == team_folder
    assert member.hub_project_root is None
