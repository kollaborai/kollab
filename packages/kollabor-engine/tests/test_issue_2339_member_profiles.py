"""Per-member Profile selection when launching a team (#2339)."""

import json
from pathlib import Path

import kollabor_ai
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine.server import create_app  # type: ignore[import-not-found]

from test_rosters_routes import FakeHub, teams_routes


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

    class Profiles:
        def __init__(self, local_folder=None):
            self.local_folder = local_folder
            self.active_profile_name = "active"

        def get_profile(self, name):
            return object() if name in {"active", "saved-lead", "saved-member", "team", "override"} else None

    monkeypatch.setattr(kollabor_ai, "ProfileManager", Profiles)
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as client:
        yield client, fake, str(project)


@pytest.mark.asyncio
async def test_member_profile_precedence_and_empty_value_uses_saved_profile(team_client):
    client, hub, folder = team_client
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
    client, hub, folder = team_client
    response = await client.post(
        "/teams/crew/launch",
        json={"workspace": folder, "member_profiles": {"ghost": "team"}},
    )

    assert response.status_code == 400
    assert "ghost" in response.text
    assert hub.calls == []


@pytest.mark.asyncio
async def test_unknown_profile_is_rejected_before_any_member_starts(team_client):
    client, hub, folder = team_client
    response = await client.post(
        "/teams/crew/launch",
        json={"workspace": folder, "member_profiles": {"member": "missing-profile"}},
    )

    assert response.status_code == 400
    assert "missing-profile" in response.text
    assert hub.calls == []
