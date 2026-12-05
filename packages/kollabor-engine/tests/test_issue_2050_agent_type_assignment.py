"""Agent type assignment and prompt snapshot routes for issue #2050."""

import json
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine.server import create_app


@pytest_asyncio.fixture
async def client(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    workspace = home / "workspace"
    workspace.mkdir()
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as ac:
        ac.home = home
        ac.workspace = workspace
        yield ac


def write_agent(root: Path, name="writer", metadata=None):
    agent = root / name
    agent.mkdir(parents=True, exist_ok=True)
    (agent / "system_prompt.md").write_text("ROLE PROMPT\n", encoding="utf-8")
    if metadata is not None:
        (agent / "agent.json").write_text(json.dumps(metadata), encoding="utf-8")
    return agent


async def create_type(client, name="Analyst", ids=("alpha", "beta"), enabled=None):
    sections = [
        {"id": section_id, "title": section_id.title(), "text": f"{section_id.upper()} TEXT\n", "provider_variants": []}
        for section_id in ids
    ]
    response = await client.post(
        "/agent-types",
        json={
            "name": name,
            "description": "",
            "section_order": list(ids),
            "enabled_sections": list(enabled if enabled is not None else ids),
            "tools": ["type-tool"],
            "skills": [],
            "sections": sections,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["slug"]


@pytest.mark.asyncio
async def test_assign_clear_empty_override_and_get_fields(client):
    slug = await create_type(client)
    write_agent(client.home / ".kollab" / "agents")

    assigned = await client.put(
        "/agents/bundles/writer/definition", json={"type": slug, "scope": "global"}
    )
    assert assigned.status_code == 200
    assert assigned.json()["type"] == slug
    assert assigned.json()["sections"] is None
    assert assigned.json()["effective_sections"] == ["alpha", "beta"]
    assert assigned.json().get("type_missing") is None

    empty = await client.put(
        "/agents/bundles/writer/definition",
        json={"type": slug, "sections": [], "scope": "global"},
    )
    assert empty.json()["sections"] == []
    assert empty.json()["effective_sections"] == []
    cleared = await client.put(
        "/agents/bundles/writer/definition",
        json={"type": slug, "sections": None, "scope": "global"},
    )
    assert cleared.json()["sections"] is None
    assert cleared.json()["effective_sections"] == ["alpha", "beta"]

    fetched = await client.get("/agents/bundles/writer")
    assert fetched.json()["type"] == slug
    assert fetched.json()["sections"] is None
    assert fetched.json()["effective_sections"] == ["alpha", "beta"]


@pytest.mark.asyncio
async def test_unknown_type_and_sections_are_rejected_without_partial_write(client):
    slug = await create_type(client)
    write_agent(client.home / ".kollab" / "agents", metadata={"description": "keep"})
    route = "/agents/bundles/writer/definition"

    unknown_type = await client.put(route, json={"type": "missing", "scope": "global"})
    assert unknown_type.status_code == 400
    unknown_section = await client.put(
        route, json={"type": slug, "sections": ["unknown"], "scope": "global"}
    )
    assert unknown_section.status_code == 400
    metadata = json.loads((client.home / ".kollab/agents/writer/agent.json").read_text())
    assert metadata == {"description": "keep"}


@pytest.mark.asyncio
async def test_invalid_stored_section_prevents_type_change_write(client):
    old = await create_type(client, "Old", ("alpha",))
    new = await create_type(client, "New", ("beta",))
    agent = write_agent(client.home / ".kollab" / "agents", metadata={"type": old, "sections": ["alpha"]})

    response = await client.put(
        "/agents/bundles/writer/definition",
        json={"type": new, "sections": ["alpha"], "scope": "global"},
    )

    assert response.status_code == 400
    assert json.loads((agent / "agent.json").read_text()) == {"type": old, "sections": ["alpha"]}


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["global", "project"])
async def test_assignment_copy_on_write_uses_requested_scope(client, scope):
    from kollabor_config.config_utils import get_bundled_agents_dir

    slug = await create_type(client)
    bundled_prompt = get_bundled_agents_dir() / "coder" / "system_prompt.md"
    original = bundled_prompt.read_text(encoding="utf-8")
    body = {"type": slug, "scope": scope}
    if scope == "project":
        body["workspace"] = str(client.workspace)
    response = await client.put("/agents/bundles/coder/definition", json=body)

    assert response.status_code == 200
    target = (
        client.home / ".kollab/agents/coder/agent.json"
        if scope == "global"
        else client.workspace / ".kollab/agents/coder/agent.json"
    )
    assert json.loads(target.read_text())["type"] == slug
    assert bundled_prompt.read_text(encoding="utf-8") == original


@pytest.mark.asyncio
async def test_get_exposes_missing_assigned_type(client):
    write_agent(client.home / ".kollab" / "agents", metadata={"type": "removed", "sections": ["x"]})

    response = await client.get("/agents/bundles/writer")

    assert response.status_code == 200
    assert response.json()["type"] == "removed"
    assert response.json()["sections"] == ["x"]
    assert response.json()["type_missing"] is True


@pytest.mark.asyncio
async def test_resolved_session_prompt_uses_assignment_and_existing_prompt_is_immutable(client):
    from kollabor_engine.routes.sessions import _resolve_agent

    slug = await create_type(client, ids=("alpha",), enabled=("alpha",))
    write_agent(client.home / ".kollab" / "agents")
    assigned = await client.put(
        "/agents/bundles/writer/definition", json={"type": slug, "scope": "global"}
    )
    assert assigned.status_code == 200
    initial = _resolve_agent("writer")
    assert "ALPHA TEXT" in initial["system_prompt"]

    updated = await client.put(
        f"/agent-types/{slug}",
        json={
            "name": "Analyst",
            "description": "",
            "base_version": 1,
            "section_order": ["alpha"],
            "enabled_sections": ["alpha"],
            "tools": ["type-tool"],
            "skills": [],
            "sections": [
                {"id": "alpha", "title": "Alpha", "text": "UPDATED TEXT\n", "provider_variants": []}
            ],
        },
    )
    assert updated.status_code == 200
    current = _resolve_agent("writer")

    assert "ALPHA TEXT" in initial["system_prompt"]
    assert "UPDATED TEXT" not in initial["system_prompt"]
    assert "UPDATED TEXT" in current["system_prompt"]
