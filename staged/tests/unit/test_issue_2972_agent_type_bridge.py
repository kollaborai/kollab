"""Bundled agent roles bridge into the shared agent types store (#2972)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from kollabor_engine.server import create_app  # type: ignore[import-not-found]

from kollabor_agent.agent_manager import _read_agent_type
from kollabor_agent.agent_types import AgentTypeConflictError, AgentTypeStore


def write_role(
    root: Path,
    slug: str,
    *,
    display_name: str | None = None,
    description: str = "Role description",
    tools: list[str] | None = None,
    skills: list[str] | None = None,
) -> Path:
    folder = root / slug
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "system_prompt.md").write_text("ROLE PROMPT\n", encoding="utf-8")
    if display_name is not None:
        (folder / "agent.json").write_text(
            json.dumps(
                {
                    "display_name": display_name,
                    "description": description,
                    "tools": tools if tools is not None else ["read_file"],
                    "skills": skills if skills is not None else ["debugging"],
                }
            ),
            encoding="utf-8",
        )
    return folder


@pytest.fixture
def bundled(tmp_path):
    root = tmp_path / "bundles" / "agents"
    write_role(root, "coder", display_name="Coder", description="Writes code")
    write_role(root, "koordinator", display_name="Koordinator", description="Coordinates")
    write_role(root, "plain")
    write_role(root, "_base", display_name="Base")
    write_role(root, "system", display_name="System")
    write_role(root, "Bad Slug", display_name="Bad")
    write_role(root, "no-prompt", display_name="No Prompt")
    (root / "no-prompt" / "system_prompt.md").unlink()
    hidden = root / ".hidden"
    hidden.mkdir()
    (hidden / "system_prompt.md").write_text("hidden\n", encoding="utf-8")
    return root


@pytest.fixture
def store(tmp_path, bundled):
    return AgentTypeStore(root=tmp_path / "agent-types", bundled_root=bundled)


def edit_body(**overrides):
    body = {
        "name": "My Coder",
        "description": "Custom description",
        "section_order": [],
        "enabled_sections": [],
        "tools": ["shell"],
        "skills": [],
        "sections": [],
    }
    body.update(overrides)
    return body


def test_fresh_install_lists_and_resolves_bundled_roles(store):
    assert not store.root.exists()

    types = store.list()

    assert [item["slug"] for item in types] == ["coder", "koordinator", "plain"]
    coder = store.get("coder")
    assert coder == {
        "slug": "coder",
        "name": "Coder",
        "description": "Writes code",
        "version": 1,
        "updated_at": coder["updated_at"],
        "section_order": [],
        "enabled_sections": [],
        "tools": ["read_file"],
        "skills": ["debugging"],
        "sections": [],
    }
    assert coder["updated_at"]
    assert not store.root.exists()  # reading built-ins never writes


def test_builtin_role_without_metadata_uses_slug_defaults(store):
    plain = store.get("plain")

    assert plain["name"] == "plain"
    assert plain["description"] == ""
    assert plain["tools"] == ["*"]
    assert plain["skills"] == []


def test_malformed_bundled_metadata_falls_back_to_defaults(tmp_path):
    root = tmp_path / "bundles" / "agents"
    folder = write_role(root, "broken")
    (folder / "agent.json").write_text("{not json", encoding="utf-8")
    store = AgentTypeStore(root=tmp_path / "agent-types", bundled_root=root)

    broken = store.get("broken")

    assert broken["name"] == "broken"
    assert broken["description"] == ""
    assert broken["tools"] == ["*"]


def test_builtin_versions_and_lock_path(store):
    assert store.versions("coder") == [
        {"version": 1, "updated_at": store.get("coder")["updated_at"]}
    ]
    assert store.lock_path("coder") is None


def test_unknown_slug_is_still_missing(store):
    with pytest.raises(FileNotFoundError):
        store.get("ghost")
    with pytest.raises(FileNotFoundError):
        store.versions("ghost")
    with pytest.raises(FileNotFoundError):
        store.lock_path("ghost")


def test_saving_a_builtin_materializes_version_one_then_edits(store):
    saved = store.save("coder", {**edit_body(), "base_version": 1})

    assert saved["version"] == 2
    assert saved["name"] == "My Coder"
    assert saved["tools"] == ["shell"]
    first = store.read_version("coder", 1)
    assert first["name"] == "Coder"
    assert first["tools"] == ["read_file"]
    assert [item["version"] for item in store.versions("coder")] == [2, 1]
    assert [item["slug"] for item in store.list()] == ["coder", "koordinator", "plain"]
    assert store.get("coder")["name"] == "My Coder"


def test_saving_builtin_with_stale_base_version_conflicts_without_writing(store):
    with pytest.raises(AgentTypeConflictError):
        store.save("coder", {**edit_body(), "base_version": 2})

    assert not store.root.exists()
    assert store.get("coder")["name"] == "Coder"


def test_create_avoids_a_builtin_slug_collision(store):
    created = store.create(
        "Coder",
        "A new type",
        section_order=[],
        enabled_sections=[],
        tools=["*"],
        skills=[],
        sections=[],
    )

    assert created["slug"] == "coder-2"
    assert store.get("coder")["name"] == "Coder"
    assert [item["slug"] for item in store.list()] == ["coder", "coder-2", "koordinator", "plain"]


def test_restoring_a_builtin_materializes_then_writes_a_new_version(store):
    restored = store.restore("coder", 1, 1)

    assert restored["version"] == 2
    assert restored["name"] == "Coder"
    assert [item["version"] for item in store.versions("coder")] == [2, 1]


def test_agent_manager_reads_builtin_type_without_user_snapshot(tmp_path, monkeypatch, bundled):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr("kollabor_agent.agent_types.get_bundled_agents_dir", lambda: bundled)

    data = _read_agent_type("coder")

    assert data["slug"] == "coder"
    assert data["version"] == 1
    assert not (tmp_path / "home" / ".kollab" / "agent-types").exists()
    with pytest.raises(FileNotFoundError):
        _read_agent_type("ghost")


@pytest_asyncio.fixture
async def client(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("KOLLAB_ENGINE_BYPASS_AUTH", "1")
    workspace = home / "workspace"
    workspace.mkdir()
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as ac:
        ac.home = home
        ac.workspace = workspace
        yield ac


@pytest.mark.asyncio
async def test_fresh_install_lists_bundled_roles_over_http(client):
    response = await client.get("/agent-types")

    assert response.status_code == 200
    body = response.json()
    slugs = [item["slug"] for item in body["types"]]
    assert "koordinator" in slugs
    assert "coder" in slugs
    assert body["count"] == len(slugs)
    assert not (client.home / ".kollab" / "agent-types").exists()

    detail = await client.get("/agent-types/koordinator")
    assert detail.status_code == 200
    assert detail.json()["version"] == 1
    history = await client.get("/agent-types/koordinator/versions")
    assert history.status_code == 200
    assert history.json()["versions"] == [
        {"version": 1, "updated_at": detail.json()["updated_at"]}
    ]


@pytest.mark.asyncio
async def test_assigning_bundled_role_type_resolves_without_type_missing(client):
    agent = client.home / ".kollab" / "agents" / "writer"
    agent.mkdir(parents=True)
    (agent / "system_prompt.md").write_text("ROLE PROMPT\n", encoding="utf-8")

    assigned = await client.put(
        "/agents/bundles/writer/definition", json={"type": "koordinator", "scope": "global"}
    )

    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["type"] == "koordinator"
    assert assigned.json().get("type_missing") is None
    assert assigned.json()["effective_sections"] == []
    read = await client.get("/agents/bundles/writer")
    assert read.status_code == 200
    assert read.json().get("type_missing") is None
    assert read.json()["type"] == "koordinator"


@pytest.mark.asyncio
async def test_builtin_type_rejects_unknown_section_and_unknown_type(client):
    agent = client.home / ".kollab" / "agents" / "writer"
    agent.mkdir(parents=True)
    (agent / "system_prompt.md").write_text("ROLE PROMPT\n", encoding="utf-8")

    bad_section = await client.put(
        "/agents/bundles/writer/definition",
        json={"type": "koordinator", "sections": ["alpha"], "scope": "global"},
    )
    assert bad_section.status_code == 400
    assert "unknown type section" in bad_section.json()["detail"]

    unknown = await client.put(
        "/agents/bundles/writer/definition", json={"type": "ghost", "scope": "global"}
    )
    assert unknown.status_code == 400
    assert unknown.json()["detail"] == "Unknown agent type"
