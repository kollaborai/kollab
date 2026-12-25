"""Settings > Prompts lists only sections a role sends, and every one it lists opens (#3300)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from kollabor_engine.routes import prompts

from kollabor_ai.prompt_composition import get_roles_dir
from kollabor_ai.prompt_overrides import PromptOverrideStore

WRAPPERS = {"base_prompt", "engineering"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    """The bundled agents on a computer nothing has run on, opened from an empty project."""
    home, project = tmp_path / "home", tmp_path / "proj"
    home.mkdir()
    project.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("KOLLAB_PROMPT_ROLES_DIR", str(tmp_path / "roles"))
    monkeypatch.setenv("KOLLAB_PROMPT_LIBRARIES_DIR", str(tmp_path / "libraries"))
    monkeypatch.chdir(project)
    monkeypatch.setattr(prompts, "_walker", None)
    monkeypatch.setattr(prompts, "_store", PromptOverrideStore(root=tmp_path / "overrides"))
    app = FastAPI()
    app.include_router(prompts.router)
    return TestClient(app)


def defaults(client):
    return {s["key"]: s for s in client.get("/prompts/libraries").json()["libraries"][0]["sections"]}


def shared_rows(client, role, offered):
    """The Defaults rows the page offers for a role: library sections its prompt includes."""
    sections = client.get(f"/prompts/{role}/sections").json()["sections"]
    return {s["key"] for s in sections if "/_base/" in (s["source_path"] or "").replace("\\", "/")} & set(offered)


def test_files_that_only_list_includes_are_not_sections(client):
    offered = set(defaults(client))
    assert not WRAPPERS & offered
    assert {"testing", "code-review", "tool-workflow"} <= offered
    for wrapper in WRAPPERS:
        assert client.get(f"/prompts/libraries/defaults/sections/{wrapper}").status_code == 404


@pytest.mark.parametrize("role", ["team-lead", "coder"])
def test_every_shared_section_a_role_lists_opens(client, role):
    rows = shared_rows(client, role, defaults(client))
    assert ("code-review" in rows) is (role == "coder")
    for key in rows:
        reply = client.get(f"/prompts/{role}/sections/{key}")
        assert reply.status_code == 200, (role, key, reply.text)


def test_used_by_counts_the_roles_whose_prompt_includes_the_section(client):
    libraries = client.get("/prompts/libraries").json()
    used_by = {s["key"]: s["used_by"] for s in libraries["libraries"][0]["sections"]}
    sends = {key: 0 for key in used_by}
    for role in libraries["roles"]:
        for key in shared_rows(client, role, used_by):
            sends[key] += 1
    assert used_by == sends
    assert 0 < used_by["code-review"] < used_by["tool-workflow"]


def test_leaving_out_a_wrapper_never_empties_a_prompt(client):
    """Unticking "Engineering" used to save this and drop every section the pack includes."""
    whole = client.get("/prompts/coder/preview").json()["tokens"]
    get_roles_dir().mkdir(parents=True)
    (get_roles_dir() / "coder.json").write_text('{"variants": {"all": {"exclude": ["engineering"], "add": []}}}')
    assert client.get("/prompts/coder/preview").json()["tokens"] == whole


def test_a_project_agent_lists_the_shared_sections_it_sends(client, tmp_path):
    """Its own folder has no _base beside it, so the prompt reads the shared files from the next tier."""
    agent = tmp_path / "proj" / ".kollab" / "agents" / "helper"
    agent.mkdir(parents=True)
    (agent / "system_prompt.md").write_text('<trender type="include" path="../_base/base_prompt.md" />\n')
    offered = defaults(client)
    assert shared_rows(client, "helper", offered) == shared_rows(client, "team-lead", offered) != set()
    assert client.get("/prompts/helper/sections/tool-workflow").status_code == 200
