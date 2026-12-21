"""HTTP contract for named agent type routes (#2050)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine.server import create_app  # type: ignore[import-not-found]


@pytest_asyncio.fixture
async def client(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    workspace = home / "workspace"
    workspace.mkdir()
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as ac:
        ac.home = home
        ac.workspace = workspace
        yield ac


def type_body(name="Research", text="Body"):
    return {
        "name": name,
        "description": "A research type",
        "section_order": ["role"],
        "enabled_sections": ["role"],
        "tools": ["future-tool"],
        "skills": ["future-skill"],
        "sections": [
            {
                "id": "role",
                "title": "Role",
                "text": text,
                "provider_variants": [{"provider": "openai", "text": "OpenAI body"}],
            }
        ],
    }


def write_agent(root: Path, name: str, metadata=None):
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "system_prompt.md").write_text("Agent prompt", encoding="utf-8")
    if metadata is not None:
        (folder / "agent.json").write_text(json.dumps(metadata), encoding="utf-8")


@pytest.mark.asyncio
async def test_list_sorted_counts_effective_bundles_and_handles_agent_layers(client):
    first = await client.post("/agent-types", json=type_body("Zeta"))
    second = await client.post("/agent-types", json=type_body("Alpha"))
    assert first.status_code == second.status_code == 201
    global_root = client.home / ".kollab/agents"
    project_root = client.workspace / ".kollab/agents"
    write_agent(global_root, "global-type", {"type": first.json()["slug"]})
    write_agent(project_root, "global-type", {"type": second.json()["slug"]})
    write_agent(project_root, "project-type", {"type": first.json()["slug"]})
    write_agent(project_root, "untyped", None)  # missing agent.json is empty metadata
    roster = client.workspace / ".kollab/rosters/counts.json"
    roster.parent.mkdir(parents=True)
    roster.write_text(json.dumps({"name": "counts", "personas": [
        {"name": "global-persona", "agent": "global-type"},
        {"name": "project-persona", "agent": "project-type"},
        {"name": "untyped-persona", "agent": "untyped"},
    ]}))
    response = await client.get("/agent-types", params={"workspace": str(client.workspace)})
    assert response.status_code == 200
    body = response.json()
    assert [item["slug"] for item in body["types"]] == sorted(item["slug"] for item in body["types"])
    assert body["count"] == len(body["types"])
    # Bundled roles are built-in types (#2972); the two created types are listed too.
    assert {first.json()["slug"], second.json()["slug"]} <= {item["slug"] for item in body["types"]}
    counts = {item["slug"]: item["agents"] for item in body["types"]}
    assert counts[first.json()["slug"]] >= 1
    assert counts[second.json()["slug"]] == 1


@pytest.mark.asyncio
async def test_create_copy_get_ordered_sections_and_unique_slug_suffix(client):
    source = await client.post("/agent-types", json=type_body("My Type"))
    assert source.status_code == 201
    copied = await client.post(
        "/agent-types", json={"name": "My Type", "description": "Copy", "copy_from": source.json()["slug"]}
    )
    assert copied.status_code == 201
    assert copied.json()["slug"].endswith("-2")
    assert copied.json()["sections"] == source.json()["sections"]
    fetched = await client.get(f"/agent-types/{source.json()['slug']}")
    assert fetched.status_code == 200
    assert fetched.json()["sections"][0]["provider_variants"] == [{"provider": "openai", "text": "OpenAI body"}]
    assert (await client.get("/agent-types/not-found")).status_code == 404
    assert (await client.get("/agent-types/Bad_ID")).status_code == 400


@pytest.mark.asyncio
async def test_put_stale_and_invalid_data_versions_and_restore(client):
    created = await client.post("/agent-types", json=type_body())
    slug = created.json()["slug"]
    edit = {**type_body(text="New"), "base_version": 1}
    saved = await client.put(f"/agent-types/{slug}", json=edit)
    assert saved.status_code == 200 and saved.json()["version"] == 2
    assert (await client.put(f"/agent-types/{slug}", json=edit)).status_code == 409
    invalid = {**type_body(), "base_version": 2}
    invalid["section_order"] = ["missing"]
    assert (await client.put(f"/agent-types/{slug}", json=invalid)).status_code == 400
    history = await client.get(f"/agent-types/{slug}/versions")
    assert history.status_code == 200
    assert [item["version"] for item in history.json()["versions"]] == [2, 1]
    restored = await client.post(f"/agent-types/{slug}/versions/1/restore", json={"base_version": 2})
    assert restored.status_code == 200
    assert restored.json()["version"] == 3
    assert restored.json()["sections"][0]["text"] == "Body"
    assert (await client.post(f"/agent-types/{slug}/versions/999/restore", json={"base_version": 3})).status_code == 404
    assert (await client.post(f"/agent-types/{slug}/versions/no/restore", json={"base_version": 3})).status_code == 400
    assert (await client.post(f"/agent-types/{slug}/versions/1/restore", json={"base_version": 2})).status_code == 409


@pytest.mark.asyncio
async def test_put_requires_complete_editable_object_and_preserves_defaults(client):
    created = await client.post("/agent-types", json=type_body())
    slug = created.json()["slug"]
    incomplete = {**type_body(text="Changed"), "base_version": 1}
    incomplete.pop("tools")

    response = await client.put(f"/agent-types/{slug}", json=incomplete)

    assert response.status_code == 400
    fetched = await client.get(f"/agent-types/{slug}")
    assert fetched.json()["tools"] == ["future-tool"]


@pytest.mark.asyncio
async def test_put_reports_corrupt_current_pointer_as_server_error(client):
    created = await client.post("/agent-types", json=type_body())
    slug = created.json()["slug"]
    (client.home / ".kollab/agent-types" / slug / "current").write_text("x", encoding="ascii")

    response = await client.put(f"/agent-types/{slug}", json={**type_body(), "base_version": 1})

    assert response.status_code == 500


@pytest.mark.asyncio
async def test_bad_workspace_malformed_metadata_and_auth_statuses(client, monkeypatch):
    assert (await client.get("/agent-types", params={"workspace": "/etc"})).status_code == 400
    created = await client.post("/agent-types", json=type_body())
    write_agent(client.workspace / ".kollab/agents", "malformed", None)
    (client.workspace / ".kollab/agents/malformed/agent.json").write_text("{", encoding="utf-8")
    roster = client.workspace / ".kollab/rosters/malformed.json"
    roster.parent.mkdir(parents=True)
    roster.write_text(json.dumps({"name": "malformed", "personas": [{"name": "broken", "agent": "malformed"}]}))
    assert (await client.get("/agent-types", params={"workspace": str(client.workspace)})).status_code == 500
    monkeypatch.delenv("KOLLAB_ENGINE_BYPASS_AUTH", raising=False)
    response = await client.get(f"/agent-types/{created.json()['slug']}")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_post_validation_and_copy_source_statuses(client):
    assert (await client.post("/agent-types", json={"name": ""})).status_code == 400
    assert (
        await client.post("/agent-types", json={"name": "Copy", "description": "", "copy_from": "missing"})
    ).status_code == 404


@pytest.mark.asyncio
async def test_restore_rejects_unpublished_version_above_current(client):
    created = await client.post("/agent-types", json=type_body())
    assert created.status_code == 201
    slug = created.json()["slug"]
    versions = client.home / ".kollab" / "agent-types" / slug / "versions"
    shutil.copytree(versions / "1", versions / "2")
    metadata_path = versions / "2" / "type.json"
    metadata = metadata_path.read_text(encoding="utf-8").replace('"version": 1', '"version": 2')
    metadata_path.write_text(metadata, encoding="utf-8")

    response = await client.post(
        f"/agent-types/{slug}/versions/2/restore", json={"base_version": 1}
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_new_type_without_tools_allows_all_tools(client):
    body = type_body("Open")
    body.pop("tools")

    created = await client.post("/agent-types", json=body)

    assert created.status_code == 201, created.text
    assert created.json()["tools"] == ["*"]
