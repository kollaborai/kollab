"""Agent definition and skills API routes for issue #1677."""

import json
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
    workspace = home / "workspace"
    workspace.mkdir()
    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://test"
    ) as ac:
        ac.workspace = workspace
        ac.home = home
        yield ac


def write_agent(root: Path, name: str, prompt: str, metadata: dict | None = None) -> Path:
    agent = root / name
    agent.mkdir(parents=True)
    (agent / "system_prompt.md").write_text(prompt, encoding="utf-8")
    if metadata is not None:
        (agent / "agent.json").write_text(json.dumps(metadata), encoding="utf-8")
    return agent


def write_skill(root: Path, name: str, description: str) -> None:
    skill = root / name
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n",
        encoding="utf-8",
    )


@pytest.mark.asyncio
async def test_reads_project_global_and_bundled_layers(client):
    global_agents = client.home / ".kollab" / "agents"
    project_agents = client.workspace / ".kollab" / "agents"
    write_agent(global_agents, "global-only", "Global prompt", {"description": "global"})
    write_agent(project_agents, "project-only", "Project prompt", {"description": "project"})

    global_response = await client.get(
        "/agents/bundles/global-only", params={"workspace": str(client.workspace)}
    )
    project_response = await client.get(
        "/agents/bundles/project-only", params={"workspace": str(client.workspace)}
    )
    bundled_response = await client.get(
        "/agents/bundles/coder", params={"workspace": str(client.workspace)}
    )

    assert global_response.status_code == 200
    assert global_response.json()["system_prompt"] == "Global prompt"
    assert global_response.json()["layer"] == "global"
    assert global_response.json()["description"] == "global"
    assert global_response.json()["tools"] is None
    assert global_response.json()["skills"] == []
    assert project_response.status_code == 200
    assert project_response.json()["system_prompt"] == "Project prompt"
    assert project_response.json()["layer"] == "project"
    assert bundled_response.status_code == 200
    assert bundled_response.json()["layer"] == "bundled"
    assert bundled_response.json()["system_prompt"]


@pytest.mark.asyncio
async def test_bundled_prompt_write_copies_to_global_without_editing_bundle(client):
    from kollabor_config.config_utils import get_bundled_agents_dir

    bundled_prompt = get_bundled_agents_dir() / "coder" / "system_prompt.md"
    original = bundled_prompt.read_text(encoding="utf-8")

    response = await client.put(
        "/agents/bundles/coder/prompt",
        json={"text": "User-owned coder prompt", "scope": "global"},
    )

    assert response.status_code == 200
    assert response.json()["layer"] == "global"
    assert (client.home / ".kollab/agents/coder/system_prompt.md").read_text(encoding="utf-8") == (
        "User-owned coder prompt"
    )
    assert bundled_prompt.read_text(encoding="utf-8") == original


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["global", "project"])
async def test_definition_copy_keeps_bundled_base_prompt_renderable(
    client, scope, monkeypatch
):
    from kollabor_agent.agent_manager import AgentManager
    from kollabor_ai.prompt_renderer import PromptRenderer

    # This test checks that the copied definition still resolves its
    # `<trender type="include">` of the bundled base prompt. The base prompt also
    # runs live shell probes (git log, k8s/docker detection, ...) with a 5 s
    # timeout; on a loaded CI runner one of them can time out and inject a
    # "[trender error: command timed out" line that has nothing to do with the
    # include (#2185). Stub the probes so only include resolution is asserted;
    # include errors come from a separate path and still fail the assertion.
    monkeypatch.setattr(
        PromptRenderer, "_execute_command", lambda self, command: "stubbed output"
    )

    payload = {"description": "Updated research agent", "scope": scope}
    if scope == "project":
        payload["workspace"] = str(client.workspace)

    response = await client.put("/agents/bundles/research/definition", json=payload)

    assert response.status_code == 200
    manager = AgentManager(project_path=client.workspace)
    agent = manager.get_agent("research")
    assert agent is not None
    prompt = agent.get_full_system_prompt(agent_manager=manager)
    assert "[trender error:" not in prompt
    assert "mandatory: tool-first workflow" in prompt
    copied_agent = (
        client.home / ".kollab/agents/research"
        if scope == "global"
        else client.workspace / ".kollab/agents/research"
    )
    assert not (copied_agent / "__init__.py").exists()
    assert not list(copied_agent.rglob("__pycache__"))


@pytest.mark.asyncio
async def test_manual_agent_uses_existing_tier_base_prompt_override(client):
    from kollabor_agent.agent_manager import AgentManager

    global_agents = client.home / ".kollab" / "agents"
    write_agent(
        global_agents,
        "manual-copy",
        '<trender type="include" path="../_base/base_prompt.md" />',
    )
    base_prompt = global_agents / "_base" / "base_prompt.md"
    base_prompt.parent.mkdir(parents=True)
    base_prompt.write_text("Existing tier-specific base", encoding="utf-8")

    manager = AgentManager(project_path=client.workspace)
    agent = manager.get_agent("manual-copy")

    assert agent is not None
    prompt = agent.get_full_system_prompt(agent_manager=manager)
    assert "Existing tier-specific base" in prompt
    assert "mandatory: tool-first workflow" not in prompt


@pytest.mark.asyncio
async def test_project_scope_writes_only_to_selected_workspace(client):
    response = await client.put(
        "/agents/bundles/coder/prompt",
        json={
            "text": "Project coder prompt",
            "scope": "project",
            "workspace": str(client.workspace),
        },
    )

    assert response.status_code == 200
    project_prompt = client.workspace / ".kollab/agents/coder/system_prompt.md"
    global_prompt = client.home / ".kollab/agents/coder/system_prompt.md"
    assert project_prompt.read_text(encoding="utf-8") == "Project coder prompt"
    assert not global_prompt.exists()
    resolved = await client.get(
        "/agents/bundles/coder", params={"workspace": str(client.workspace)}
    )
    assert resolved.json()["layer"] == "project"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["%2E%2E", "..%5Cevil"])
async def test_rejects_path_traversal_names(client, name):
    response = await client.put(
        f"/agents/bundles/{name}/prompt",
        json={"text": "outside", "scope": "global"},
    )

    assert response.status_code == 400
    assert not (client.home.parent / "evil" / "system_prompt.md").exists()


@pytest.mark.asyncio
async def test_definition_merge_keeps_unknown_agent_json_keys(client):
    target = write_agent(
        client.home / ".kollab" / "agents",
        "metadata-agent",
        "Prompt",
        {"description": "old", "tools": ["old-tool"], "private_extension": {"keep": True}},
    )

    response = await client.put(
        "/agents/bundles/metadata-agent/definition",
        json={
            "description": "new",
            "tools": ["read"],
            "skills": ["writing"],
            "scope": "global",
        },
    )

    assert response.status_code == 200
    stored = json.loads((target / "agent.json").read_text(encoding="utf-8"))
    assert (target / "system_prompt.md").read_text(encoding="utf-8") == "Prompt"
    assert stored == {
        "description": "new",
        "tools": ["read"],
        "skills": ["writing"],
        "private_extension": {"keep": True},
    }


@pytest.mark.asyncio
async def test_skills_catalog_merges_layers_with_project_precedence(client):
    global_skills = client.home / ".kollab" / "skills"
    project_skills = client.workspace / ".kollab" / "skills"
    write_skill(global_skills, "shared-skill", "Global description")
    write_skill(global_skills, "global-skill", "Global only")
    write_skill(project_skills, "shared-skill", "Project description")
    write_skill(project_skills, "project-skill", "Project only")

    response = await client.get("/skills", params={"workspace": str(client.workspace)})

    assert response.status_code == 200
    skills = {skill["name"]: skill for skill in response.json()["skills"]}
    assert skills["shared-skill"] == {
        "name": "shared-skill",
        "description": "Project description",
        "layer": "project",
    }
    assert skills["global-skill"]["layer"] == "global"
    assert skills["project-skill"]["layer"] == "project"
    assert "kollab-development" in skills
    assert skills["kollab-development"]["layer"] == "bundled"
    assert response.json()["count"] == len(skills)
