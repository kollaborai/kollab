"""Role titles survive agent resolution, caching and both listing routes."""

import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from kollabor_engine.routes import agents, prompts

from kollabor_agent.agent_manager import Agent, AgentManager
from kollabor_agent.runtime import AgentRuntime


@pytest.fixture
def machine(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = tmp_path / "project"
    home.mkdir()
    project.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(project)
    monkeypatch.setattr(prompts, "_walker", None)

    def write_agent(name, metadata=None):
        folder = project / ".kollab" / "agents" / name
        folder.mkdir(parents=True)
        (folder / "system_prompt.md").write_text("A role.\n", encoding="utf-8")
        if metadata is not None:
            (folder / "agent.json").write_text(json.dumps(metadata), encoding="utf-8")
        return folder

    write_agent(
        "pr-shepherd",
        {"description": "Helps reviews", "display_name": "PR Shepherd", "division": "Maintainers"},
    )
    write_agent("transaction-coordinator")
    write_agent("default", {"display_name": "My Agent", "division": "My Division"})
    return project, home, write_agent


def test_agent_and_runtime_keep_metadata_through_fresh_and_cached_reads(machine):
    project, _, _ = machine
    first = AgentManager(project_path=project).get_agent("pr-shepherd")
    assert first is not None
    assert (first.display_name, first.division) == ("PR Shepherd", "Maintainers")
    assert first._agent_ref.to_dict()["display_name"] == "PR Shepherd"
    assert first._agent_ref.to_dict()["division"] == "Maintainers"
    snapshot = first.to_dict()
    assert (snapshot["display_name"], snapshot["division"]) == ("PR Shepherd", "Maintainers")
    restored = AgentRuntime.from_dict(snapshot)
    assert (restored.display_name, restored.division) == ("PR Shepherd", "Maintainers")

    cached = AgentManager(project_path=project).get_agent("pr-shepherd")
    assert cached is not None
    assert cached._agent_ref.system_prompt == ""  # the manager actually used its cache
    assert (cached.display_name, cached.division) == ("PR Shepherd", "Maintainers")


def test_missing_or_empty_metadata_uses_the_existing_id_label(machine):
    project, _, write_agent = machine
    blank = write_agent("claim_specialist", {"display_name": "", "division": ""})
    direct = Agent.from_directory(blank)
    assert direct is not None
    assert (direct.display_name, direct.division) == ("Claim Specialist", "")
    manager = AgentManager(project_path=project)
    agent = manager.get_agent("transaction-coordinator")
    assert agent is not None
    assert (agent.display_name, agent.division) == ("Transaction Coordinator", "")


def test_preexisting_cache_without_new_fields_is_refreshed(machine):
    project, home, _ = machine
    AgentManager(project_path=project).list_agents()
    cache = home / ".kollab" / "agent_metadata.cache"
    content = json.loads(cache.read_text(encoding="utf-8"))
    content["version"] = 7
    for agent in content["agents"].values():
        agent.pop("display_name", None)
        agent.pop("division", None)
    cache.write_text(json.dumps(content), encoding="utf-8")

    loaded = AgentManager(project_path=project).get_agent("pr-shepherd")
    assert loaded is not None
    assert (loaded.display_name, loaded.division) == ("PR Shepherd", "Maintainers")


def test_editing_a_local_agent_preserves_its_role_metadata(machine):
    project, _, _ = machine
    manager = AgentManager(project_path=project)
    assert manager.get_agent("pr-shepherd") is not None
    assert manager.update_agent("pr-shepherd", "pr-shepherd", description="Updated")
    agent = manager.get_agent("pr-shepherd")
    assert agent is not None
    assert (agent.description, agent.display_name, agent.division) == (
        "Updated", "PR Shepherd", "Maintainers"
    )


@pytest.mark.parametrize("route,id_field", [("/prompts", "bundle"), ("/agents/bundles", "name")])
def test_listing_routes_return_effective_metadata_and_fallback(machine, route, id_field):
    app = FastAPI()
    app.include_router(prompts.router)
    app.include_router(agents.router)
    response = TestClient(app).get(route)
    assert response.status_code == 200
    rows = {row[id_field]: row for row in response.json()["bundles"]}
    assert (rows["pr-shepherd"]["display_name"], rows["pr-shepherd"]["division"]) == (
        "PR Shepherd", "Maintainers"
    )
    assert (rows["transaction-coordinator"]["display_name"], rows["transaction-coordinator"]["division"]) == (
        "Transaction Coordinator", ""
    )
    assert (rows["default"]["display_name"], rows["default"]["division"]) == (
        "My Agent", "My Division"
    )


def test_bundled_roles_have_titles_and_divisions():
    agents_dir = Path(__file__).resolve().parents[2] / "bundles" / "agents"
    expected = {
        "default": ("Agent", "Core"),
        "coder": ("Coder", "Core"),
        "research": ("Research", "Core"),
        "koordinator": ("Koordinator", "Core"),
        "kollabor": ("Kollabor", "Core"),
        "native": ("Native", "Engineering"),
        "tech-dude": ("Tech Dude", "Engineering"),
        "creative-writer": ("Creative Writer", "Writing"),
        "technical-writer": ("Technical Writer", "Writing"),
        "data-analyst": ("Data Analyst", "Data"),
        "community": ("Community", "Kollab Maintainers"),
        "maintainer": ("Maintainer", "Kollab Maintainers"),
        "pr-shepherd": ("PR Shepherd", "Kollab Maintainers"),
        "release-planner": ("Release Planner", "Kollab Maintainers"),
        "triager": ("Triager", "Kollab Maintainers"),
    }
    for name, values in expected.items():
        role_dir = agents_dir / name
        if not role_dir.exists():
            role_dir = agents_dir.parents[1] / ".kollab" / "agents" / name
        metadata = json.loads((role_dir / "agent.json").read_text(encoding="utf-8"))
        assert (metadata.get("display_name"), metadata.get("division")) == values, name
