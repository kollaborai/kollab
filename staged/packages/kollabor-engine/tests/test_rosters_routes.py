"""Roster and team routes: listing, avatar files, and launching a team into a folder."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import kollabor_engine.routes.rosters as rosters_routes  # type: ignore[import-not-found]
import kollabor_engine.routes.teams as teams_routes  # type: ignore[import-not-found]
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine.server import create_app  # type: ignore[import-not-found]

from plugins.hub import rosters

MARKETING = ["campaign-lead", "brand-strategist", "copywriter", "growth-analyst", "social-lead", "content-editor"]


@pytest.fixture
def folders(tmp_path, monkeypatch):
    """A user config directory and a project folder of their own."""
    monkeypatch.setattr(rosters, "get_config_directory", lambda: tmp_path / "home" / ".kollab")
    folder = tmp_path / "proj"
    folder.mkdir()
    return SimpleNamespace(user=tmp_path / "home" / ".kollab", project=os.path.realpath(folder))


@pytest_asyncio.fixture
async def client(folders):
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as ac:
        yield ac


def put(path, data, binary=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if binary:
        path.write_bytes(data)
    else:
        path.write_text(data if isinstance(data, str) else json.dumps(data))


@pytest.mark.asyncio
async def test_rosters_lists_gems_and_the_example_crew_with_avatar_descriptors(client, folders):
    body = (await client.get("/rosters", params={"workspace": folders.project})).json()
    by_name = {r["name"]: r for r in body["rosters"]}
    assert body["default"] == "gems" and body["workspace"] == folders.project
    assert len(by_name["gems"]["personas"]) == 24
    lapis = by_name["gems"]["personas"][0]
    assert lapis["name"] == "lapis" and lapis["avatar"] == {"kind": "gem"} and lapis["agent"] == "coder"
    kinds = {p["avatar"]["kind"] for p in by_name["marketing-crew"]["personas"]}
    assert kinds == {"gem"}
    assert body["problems"] == []


@pytest.mark.asyncio
async def test_marketing_roster_description_matches_its_gem_avatars(client, folders):
    body = (await client.get("/rosters", params={"workspace": folders.project})).json()
    marketing = next(roster for roster in body["rosters"] if roster["name"] == "marketing-crew")

    assert "emoji avatars" not in marketing["description"]
    assert {persona["avatar"]["kind"] for persona in marketing["personas"]} == {"gem"}


@pytest.mark.asyncio
async def test_project_roster_with_an_image_avatar_and_the_default_roster(client, folders):
    put(
        folders.project + "/.kollab/rosters/crew.json",
        {"name": "crew", "personas": [{"name": "ana", "avatar": {"kind": "image", "src": "faces/ana.png"}},
                                      {"name": "web", "avatar": {"kind": "image", "src": "https://x.test/w.png"}}]},
    )
    put(folders.project + "/.kollab/config.json", {"plugins": {"hub": {"roster": "crew"}}})
    body = (await client.get("/rosters", params={"workspace": folders.project})).json()
    assert body["default"] == "crew"
    crew = next(r for r in body["rosters"] if r["name"] == "crew")
    ana, web = crew["personas"]
    assert ana["avatar"] == {"kind": "image", "url": "/rosters/crew/avatars/faces/ana.png"}
    assert web["avatar"] == {"kind": "image", "url": "https://x.test/w.png"}


@pytest.mark.asyncio
async def test_a_bad_workspace_is_a_400(client, folders):
    assert (await client.get("/rosters", params={"workspace": "/no/such/folder"})).status_code == 400


@pytest.mark.asyncio
async def test_avatar_files_are_served_from_the_roster_folder_only(client, folders):
    base = folders.project + "/.kollab/rosters"
    put(base + "/crew.json", {"name": "crew", "personas": [{"name": "ana"}]})
    put(base + "/faces/ana.png", b"\x89PNG-bytes", binary=True)
    put(base + "/faces/bad.html", "<script>", binary=False)
    put(os.path.dirname(base) + "/secret.png", b"secret", binary=True)  # outside the roster folder
    params = {"workspace": folders.project}

    ok = await client.get("/rosters/crew/avatars/faces/ana.png", params=params)
    assert ok.status_code == 200 and ok.content == b"\x89PNG-bytes" and ok.headers["content-type"] == "image/png"
    assert "sandbox" in ok.headers["content-security-policy"]

    for refused in (
        "/rosters/crew/avatars/../secret.png",
        "/rosters/crew/avatars/%2e%2e/secret.png",
        "/rosters/crew/avatars/..%2fsecret.png",
        "/rosters/crew/avatars//etc/passwd",
        "/rosters/crew/avatars/crew.json",  # not an image type: the roster file is never served
        "/rosters/crew/avatars/faces/bad.html",
        "/rosters/crew/avatars/faces/missing.png",
        "/rosters/nonesuch/avatars/faces/ana.png",
    ):
        assert (await client.get(refused, params=params)).status_code == 404, refused


@pytest.mark.asyncio
async def test_teams_list_resolves_members(client, folders):
    body = (await client.get("/teams", params={"workspace": folders.project})).json()
    marketing = next(t for t in body["teams"] if t["name"] == "marketing")
    assert marketing["lead"] == "campaign-lead" and marketing["roster"] == "marketing-crew"
    maya = next(m for m in marketing["members"] if m["persona"]["name"] == "brand-strategist")
    assert maya["reports_to"] == "campaign-lead" and maya["agent"] == "research"
    assert maya["persona"]["avatar"]["kind"] == "gem"
    assert {"engineering", "startup"} <= {t["name"] for t in body["teams"]}


class FakeHub:
    """Stands in for the presence view and for POST /sessions: starting a session makes it live."""

    def __init__(self, folder, live=()):
        self.folder, self.calls = folder, []
        self.agents = [{"identity": n, "project": folder} for n in live]

    def get_agents(self, use_cache=True):
        return list(self.agents)

    async def create_session(self, body, request):
        self.calls.append(body)
        self.agents.append({"identity": body.identity.rpartition("/")[2], "project": self.folder})
        return {"session_id": f"s-{len(self.calls)}", "identity": body.identity}


@pytest.fixture
def hub(folders, monkeypatch):
    fake = FakeHub(folders.project)
    monkeypatch.setattr(teams_routes, "_bridge", fake)
    monkeypatch.setattr(teams_routes, "create_session", fake.create_session)
    return fake


@pytest.mark.asyncio
async def test_launch_starts_every_member_lead_first_and_a_second_call_starts_none(client, folders, hub):
    first = (await client.post("/teams/marketing/launch", json={"workspace": folders.project})).json()
    assert first["started"] == MARKETING
    assert first["skipped"] == [] and first["failed"] == []
    assert first["excluded"] == []
    assert [s["session_id"] for s in first["sessions"]] == [f"s-{i}" for i in range(1, 7)]

    lead, maya = hub.calls[0], hub.calls[1]
    assert (lead.identity, lead.agent, lead.workspace) == ("marketing-crew/campaign-lead", "team-lead", folders.project)
    # A member with no profile of its own names none: POST /sessions picks, as it does for New Session.
    assert all(c.profile is None for c in hub.calls)
    assert maya.agent == "research" and "you report to: campaign-lead" in maya.launch_brief

    again = (await client.post("/teams/marketing/launch", json={"workspace": folders.project})).json()
    assert again["started"] == [] and again["sessions"] == []
    assert [s["reason"] for s in again["skipped"]] == ["live"] * 6
    assert len(hub.calls) == 6


@pytest.mark.asyncio
async def test_launch_skips_members_already_live_and_reports_failures(client, folders, hub, monkeypatch):
    hub.agents.append({"identity": "campaign-lead", "project": folders.project})
    # another folder's hub does not count
    hub.agents.append({"identity": "brand-strategist", "project": "/some/other/folder"})

    real = hub.create_session

    async def flaky(body, request):
        if body.identity.endswith("copywriter"):
            raise teams_routes.HTTPException(status_code=404, detail="Profile 'x' not found")
        return await real(body, request)

    monkeypatch.setattr(teams_routes, "create_session", flaky)
    body = (await client.post("/teams/marketing/launch", json={"workspace": folders.project, "profile": "fast"})).json()
    assert body["skipped"] == [{"persona": "campaign-lead", "reason": "live"}]
    assert body["started"] == ["brand-strategist", "growth-analyst", "social-lead", "content-editor"]
    assert body["failed"] == [{"persona": "copywriter", "error": "Profile 'x' not found"}]
    assert all(c.profile == "fast" for c in hub.calls)


@pytest.mark.asyncio
async def test_launch_rejects_an_unknown_team_and_a_bad_folder(client, folders, hub):
    assert (await client.post("/teams/nonesuch/launch", json={"workspace": folders.project})).status_code == 404
    assert (await client.post("/teams/marketing/launch", json={"workspace": "/no/such/folder"})).status_code == 400


def test_a_persona_fills_the_session_request_but_the_caller_wins(folders):
    body = SimpleNamespace(identity="brand-strategist", workspace=folders.project, agent=None, profile="default")
    rosters_routes.apply_persona(body)
    assert body.agent == "research"

    body = SimpleNamespace(identity="brand-strategist", workspace=folders.project, agent="coder", profile="mine")
    rosters_routes.apply_persona(body)
    assert (body.agent, body.profile) == ("coder", "mine")

    body = SimpleNamespace(identity="not-a-persona", workspace=folders.project, agent=None, profile="default")
    rosters_routes.apply_persona(body)
    assert body.agent is None


@pytest.mark.parametrize("named", [None, "default"])
def test_a_persona_profile_applies_when_the_caller_names_none(folders, named):
    crew = {"name": "crew", "personas": [{"name": "ana", "profile": "fast"}]}
    put(folders.project + "/.kollab/rosters/crew.json", crew)
    body = SimpleNamespace(identity="ana", workspace=folders.project, agent=None, profile=named)
    rosters_routes.apply_persona(body)
    assert body.profile == "fast"


@pytest.mark.asyncio
async def test_agents_rows_carry_the_folders_roster_and_persona_fields(client, folders, monkeypatch):
    import kollabor_engine.routes.agents as agents_routes  # type: ignore[import-not-found]

    live = [{"agent_id": "a1", "identity": "campaign-lead", "state": "idle", "project": folders.project}]
    monkeypatch.setattr(agents_routes, "_bridge", SimpleNamespace(get_agents=lambda use_cache=True: list(live)))
    put(folders.project + "/.kollab/config.json", {"plugins": {"hub": {"roster": "marketing-crew"}}})

    rows = (await client.get("/agents", params={"workspace": folders.project})).json()["agents"]
    by_name = {r["name"]: r for r in rows}
    assert [r["name"] for r in rows][:3] == ["koordinator", "campaign-lead", "brand-strategist"]
    assert "lapis" not in by_name  # this folder draws from the marketing crew
    maya = by_name["brand-strategist"]
    assert (maya["roster"], maya["display_name"], maya["agent"], maya["agent_type"]) == (
        "marketing-crew", "Brand Strategist", "research", "research")
    assert maya["avatar"] == {"kind": "gem"} and maya["color"] == [92, 138, 214]
    assert by_name["campaign-lead"]["active"] is True

    # another folder still launches gems, and a persona of another roster that is live there is listed
    other = os.path.join(os.path.dirname(folders.project), "other")
    os.makedirs(other, exist_ok=True)
    live.append({"agent_id": "a2", "identity": "copywriter", "state": "idle", "project": other})
    rows = (await client.get("/agents", params={"workspace": other})).json()["agents"]
    by_name = {r["name"]: r for r in rows}
    assert by_name["lapis"]["roster"] == "gems" and by_name["lapis"]["avatar"] == {"kind": "gem"}
    theo = by_name["copywriter"]
    assert theo["pool"] is False and theo["roster"] == "marketing-crew" and theo["display_name"] == "Copywriter"
    assert theo["avatar"] == {"kind": "gem"} and theo["color"] == [176, 96, 178]


@pytest.mark.asyncio
async def test_selection_uses_effective_tree_and_sends_mission_only_to_selected_lead(
    client, folders, hub, monkeypatch
):
    from kollabor_engine import server as engine_server  # type: ignore[import-not-found]

    delivered = []
    sessions = {}

    class RecordingSession:
        def __init__(self, identity):
            self.identity = identity

        async def send_message(self, message):
            delivered.append((self.identity, message))
            return {"accepted": True}

    async def create_with_sender(body, request):
        session = await hub.create_session(body, request)
        sessions[session["session_id"]] = RecordingSession(body.identity)
        return session

    monkeypatch.setattr(teams_routes, "create_session", create_with_sender)
    monkeypatch.setattr(engine_server, "get_session_registry", lambda: sessions)

    response = await client.post(
        "/teams/marketing/launch",
        json={
            "workspace": folders.project,
            "members": ["campaign-lead", "content-editor"],
            "lead": "content-editor",
            "mission": "prepare the release",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["started"] == ["content-editor", "campaign-lead"]
    assert body["excluded"] == ["brand-strategist", "copywriter", "growth-analyst", "social-lead"]
    assert "you report to: campaign-lead" in hub.calls[0].launch_brief
    assert "copywriter" not in hub.calls[0].launch_brief
    assert delivered == [("marketing-crew/content-editor", "prepare the release")]


@pytest.mark.parametrize(
    "selection",
    [
        {"members": ["campaign-lead"], "exclude": ["brand-strategist"]},
        {"members": ["unknown"]},
        {"members": ["campaign-lead", "campaign-lead"]},
        {"members": ["brand-strategist"]},
        {"members": ["campaign-lead", "brand-strategist"], "lead": "copywriter"},
    ],
)
@pytest.mark.asyncio
async def test_invalid_selection_is_a_400_and_starts_nothing(client, folders, hub, selection):
    response = await client.post(
        "/teams/marketing/launch",
        json={"workspace": folders.project, **selection},
    )

    assert response.status_code == 400
    assert hub.calls == []


@pytest.mark.asyncio
async def test_live_selected_lead_does_not_receive_mission(client, folders, hub):
    hub.agents.append({"identity": "campaign-lead", "project": folders.project})

    response = await client.post(
        "/teams/marketing/launch",
        json={
            "workspace": folders.project,
            "members": ["campaign-lead", "brand-strategist"],
            "mission": "do not send twice",
        },
    )

    body = response.json()
    assert body["skipped"] == [{"persona": "campaign-lead", "reason": "live"}]
    assert body["notes"] == ["mission not sent, campaign-lead is already live"]
    assert body["started"] == ["brand-strategist"]
