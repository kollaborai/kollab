"""Saved agents, running bundles, and type counts for #3058."""

import json
from types import SimpleNamespace

import kollabor_engine.routes.agents as agents_routes
import kollabor_engine.server as server
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from plugins.hub.rosters import load_library


@pytest_asyncio.fixture
async def client(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    workspace = home / "work"
    workspace.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("KOLLAB_CONFIG_DIR", raising=False)
    monkeypatch.chdir(workspace)
    monkeypatch.setattr(agents_routes, "_bridge", SimpleNamespace(get_agents=lambda **_: []))
    monkeypatch.setattr(server, "get_session_registry", lambda: {})
    async with AsyncClient(transport=ASGITransport(app=server.create_app()), base_url="http://test") as ac:
        ac.home = home
        ac.workspace = workspace
        yield ac


@pytest.mark.asyncio
async def test_save_update_and_library_cache_sees_atomic_write(client):
    before = load_library(client.workspace)
    assert "my-agents" not in before.rosters
    first = await client.put("/agents/mine/freeman", json={"display_name": " Freeman ", "agent": "restaurant-manager"})
    assert first.status_code == 200, first.text
    assert first.json()["ref"] == "my-agents/freeman"
    assert first.json()["display_name"] == "Freeman"
    path = client.home / ".kollab/rosters/my-agents.json"
    data = json.loads(path.read_text())
    assert data["name"] == "my-agents" and data["display_name"] == "My Agents"
    assert data["avatar"] == {"kind": "gem"}
    assert data["personas"] == [
        {"name": "freeman", "display_name": "Freeman", "agent": "restaurant-manager", "avatar": {"kind": "gem"}}
    ]
    assert load_library(client.workspace).rosters["my-agents"].personas[0].agent == "restaurant-manager"
    second = await client.put("/agents/mine/freeman", json={"display_name": "Freeman", "agent": "kitchen-manager"})
    assert second.status_code == 200
    assert len(json.loads(path.read_text())["personas"]) == 1
    assert load_library(client.workspace).rosters["my-agents"].personas[0].agent == "kitchen-manager"
    digit = await client.put("/agents/mine/42", json={"display_name": "42", "agent": "default"})
    assert digit.status_code == 200
    assert any(p.name == "42" for p in load_library(client.workspace).rosters["my-agents"].personas)


@pytest.mark.asyncio
async def test_invalid_names_and_type_rejected_without_write(client):
    for name in ("INVALID", "two--words", "x" * 41):
        response = await client.put(f"/agents/mine/{name}", json={"display_name": name, "agent": "coder"})
        assert response.status_code == 400
    response = await client.put("/agents/mine/freeman", json={"display_name": "Freeman", "agent": "unknown-role-3058"})
    assert response.status_code == 400 and isinstance(response.json()["detail"], str)
    custom = await client.post("/agent-types", json={"name": "No Bundle 3058", "description": ""})
    assert custom.status_code == 201
    response = await client.put(
        "/agents/mine/freeman", json={"display_name": "Freeman", "agent": custom.json()["slug"]}
    )
    assert response.status_code == 400
    assert not (client.home / ".kollab/rosters/my-agents.json").exists()


@pytest.mark.asyncio
async def test_conflict_with_another_visible_roster(client):
    root = client.workspace / ".kollab/rosters"
    root.mkdir(parents=True)
    (root / "other.json").write_text(json.dumps({"name": "other", "personas": [{"name": "freeman"}]}))
    response = await client.put("/agents/mine/freeman", json={"display_name": "Freeman", "agent": "coder"})
    assert response.status_code == 409
    assert response.json()["detail"] == "That name belongs to another roster's agent."


@pytest.mark.asyncio
async def test_live_agent_uses_registry_bundle_and_gem(client, monkeypatch):
    row = {"identity": "freeman", "agent_id": "id1", "project": str(client.workspace), "state": "idle"}
    monkeypatch.setattr(agents_routes, "_bridge", SimpleNamespace(get_agents=lambda **_: [row]))
    session = SimpleNamespace(
        agent="restaurant-manager", requested_identity="freeman", workspace=str(client.workspace), alive=True
    )
    monkeypatch.setattr(server, "get_session_registry", lambda: {"s": session})
    response = await client.get("/agents", params={"workspace": str(client.workspace)})
    found = next(item for item in response.json()["agents"] if item["name"] == "freeman")
    assert found["agent"] == found["agent_type"] == "restaurant-manager"
    assert found["avatar"] == {"kind": "gem"}
    live = next(item for item in response.json()["live"] if item["name"] == "freeman")
    assert live["agent"] == live["agent_type"] == "restaurant-manager"


@pytest.mark.asyncio
async def test_counts_distinct_personas_and_live_non_personas(client, monkeypatch):
    for name in ("Special 3058", "Other 3058"):
        assert (await client.post("/agent-types", json={"name": name, "description": ""})).status_code == 201
    previous = (await client.get("/agent-types", params={"workspace": str(client.workspace)})).json()
    default_before = next(t["agents"] for t in previous["types"] if t["slug"] == "default")
    root = client.workspace / ".kollab"
    bundle = root / "agents/alias-3058"
    bundle.mkdir(parents=True)
    (bundle / "system_prompt.md").write_text("role")
    (bundle / "agent.json").write_text(json.dumps({"type": "special-3058"}))
    roster = root / "rosters"
    roster.mkdir()
    (roster / "custom.json").write_text(
        json.dumps(
            {
                "name": "custom",
                "personas": [
                    {"name": "p-one", "agent": "alias-3058"},
                    {"name": "p-two", "agent": "special-3058"},
                    {"name": "p-default", "agent": ""},
                ],
            }
        )
    )
    baseline = (await client.get("/agent-types", params={"workspace": str(client.workspace)})).json()
    counts = {t["slug"]: t["agents"] for t in baseline["types"]}
    assert counts["special-3058"] == 2
    assert counts["default"] == default_before + 1
    rows = [
        {"identity": n, "agent": "alias-3058", "agent_id": n, "project": str(client.workspace), "state": "idle"}
        for n in ("p-one", "live-only")
    ]
    monkeypatch.setattr(agents_routes, "_bridge", SimpleNamespace(get_agents=lambda **_: rows))
    result = (await client.get("/agent-types", params={"workspace": str(client.workspace)})).json()
    counts2 = {t["slug"]: t["agents"] for t in result["types"]}
    assert counts2["special-3058"] == 3


@pytest.mark.asyncio
async def test_saved_persona_keeps_look_while_presence_reports_running_bundle(client, monkeypatch):
    created = await client.put("/agents/mine/freeman", json={"display_name": "Freeman", "agent": "restaurant-manager"})
    assert created.status_code == 200
    row = {"identity": "freeman", "agent_id": "id1", "agent_name": "kitchen-manager", "project": str(client.workspace)}
    monkeypatch.setattr(agents_routes, "_bridge", SimpleNamespace(get_agents=lambda **_: [row]))
    session = SimpleNamespace(
        agent="restaurant-manager", requested_identity="freeman", workspace=str(client.workspace), alive=True
    )
    monkeypatch.setattr(server, "get_session_registry", lambda: {"s": session})
    response = await client.get("/agents", params={"workspace": str(client.workspace)})
    found = next(item for item in response.json()["agents"] if item["name"] == "freeman")
    # What it runs now, and the type saved for it (used from its next start).
    assert found["agent"] == "kitchen-manager"
    assert found["agent_type"] == "restaurant-manager"
    assert found["roster"] == "my-agents" and found["avatar"] == {"kind": "gem"}
    assert load_library(client.workspace).rosters["my-agents"].personas[0].agent == "restaurant-manager"


@pytest.mark.asyncio
async def test_live_persona_from_another_roster_falls_back_to_its_own_bundle(client, monkeypatch):
    roster = client.workspace / ".kollab/rosters/other.json"
    roster.parent.mkdir(parents=True)
    roster.write_text(
        json.dumps(
            {
                "name": "other",
                "personas": [
                    {"name": "freeman", "agent": "restaurant-manager", "avatar": {"kind": "emoji", "value": "★"}}
                ],
            }
        )
    )
    row = {"identity": "freeman", "agent_id": "id1", "project": str(client.workspace)}
    monkeypatch.setattr(agents_routes, "_bridge", SimpleNamespace(get_agents=lambda **_: [row]))
    response = await client.get("/agents", params={"workspace": str(client.workspace)})
    found = next(item for item in response.json()["agents"] if item["name"] == "freeman")
    assert found["agent"] == "restaurant-manager" and found["avatar"] == {"kind": "emoji", "value": "★"}
    live = next(item for item in response.json()["live"] if item["name"] == "freeman")
    assert live["agent"] == live["agent_type"] == "restaurant-manager"


@pytest.mark.asyncio
async def test_presence_matches_the_registered_process_when_names_repeat(client, monkeypatch):
    row = {"identity": "freeman", "agent_id": "process-two", "project": str(client.workspace)}
    monkeypatch.setattr(agents_routes, "_bridge", SimpleNamespace(get_agents=lambda **_: [row]))
    sessions = {
        key: SimpleNamespace(
            agent=bundle,
            daemon=SimpleNamespace(identity="freeman", _daemon_image=key),
            workspace=str(client.workspace),
            alive=True,
        )
        for key, bundle in (("process-one", "restaurant-manager"), ("process-two", "kitchen-manager"))
    }
    monkeypatch.setattr(server, "get_session_registry", lambda: sessions)
    response = await client.get("/agents", params={"workspace": str(client.workspace)})
    found = next(item for item in response.json()["agents"] if item["name"] == "freeman")
    assert found["agent"] == "kitchen-manager"


@pytest.mark.asyncio
async def test_saving_a_round_one_name_keeps_the_running_agent_and_restart_identity(client, monkeypatch):
    from kollabor_engine.routes.rosters import apply_persona

    from plugins.hub.rosters import find_persona

    row = {
        "identity": "Freeman",
        "agent_id": "old",
        "agent_name": "restaurant-manager",
        "project": str(client.workspace),
    }
    monkeypatch.setattr(agents_routes, "_bridge", SimpleNamespace(get_agents=lambda **_: [row]))
    before = (await client.get("/agent-types", params={"workspace": str(client.workspace)})).json()
    before_counts = {item["slug"]: item["agents"] for item in before["types"]}
    saved = await client.put("/agents/mine/freeman", json={"display_name": "Freeman", "agent": "kitchen-manager"})
    assert saved.status_code == 200
    response = (await client.get("/agents", params={"workspace": str(client.workspace)})).json()
    matching = [item for item in response["agents"] if item["name"].lower() == "freeman"]
    assert len(matching) == 1
    assert matching[0]["name"] == "Freeman" and matching[0]["roster"] == "my-agents"
    assert matching[0]["agent"] == "restaurant-manager" and matching[0]["active"]
    after = (await client.get("/agent-types", params={"workspace": str(client.workspace)})).json()
    after_counts = {item["slug"]: item["agents"] for item in after["types"]}
    assert after_counts["restaurant-manager"] == before_counts["restaurant-manager"] - 1
    assert after_counts["kitchen-manager"] == before_counts["kitchen-manager"] + 1
    assert find_persona("Freeman", client.workspace).name == "freeman"
    request = SimpleNamespace(identity="Freeman", agent=None, profile=None)
    apply_persona(request, str(client.workspace))
    assert request.identity == "Freeman" and request.agent == "kitchen-manager"


def test_a_session_started_from_a_roster_ref_reports_the_hub_name():
    from kollabor_engine.session import EngineSession

    session = EngineSession(session_id="r1", profile=None, approval_mode="")
    session.daemon = SimpleNamespace(identity="my-agents/rosa", agent_name="real-estate", pid=1, alive=True)

    assert session.to_dict()["identity"] == "rosa"
