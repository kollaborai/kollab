"""Shared agent headers survive upgrades with an older installed wrapper."""

import shutil
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from kollabor_engine.routes import prompts

from kollabor_agent.agent_manager import AgentManager
from kollabor_ai.prompt_composition import save_composition
from kollabor_ai.prompt_overrides import PromptOverrideStore
from kollabor_ai.prompt_sections import PromptSectionWalker
from kollabor_config import config_utils

SHARED_HEADER = "Shared behavior belongs in this section."
IDENTITY = "I am the coder agent."
OLD_WRAPPER = '<trender type="include" path="sections/01-session-context.md" />\n'
NEW_WRAPPER = (
    '<trender type="include" path="sections/shared-header.md" />\n'
    + OLD_WRAPPER
)


@pytest.fixture
def upgrade(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.chdir(tmp_path)
    for name in ("OVERRIDES", "LIBRARIES", "ROLES"):
        monkeypatch.delenv(f"KOLLAB_PROMPT_{name}_DIR", raising=False)

    bundled = tmp_path / "bundled-agents"
    base = bundled / "_base"
    (base / "sections").mkdir(parents=True)
    (base / "base_prompt.md").write_text(NEW_WRAPPER, encoding="utf-8")
    (base / "sections/shared-header.md").write_text(
        "Shipped shared header.\n", encoding="utf-8"
    )
    (base / "sections/01-session-context.md").write_text(
        "Session context.\n", encoding="utf-8"
    )
    coder = bundled / "coder"
    (coder / "sections").mkdir(parents=True)
    (coder / "sections/00-header.md").write_text(IDENTITY + "\n", encoding="utf-8")
    (coder / "system_prompt.md").write_text(
        '<trender type="include" path="sections/00-header.md" />\n'
        '<trender type="include" path="../_base/base_prompt.md" />\n',
        encoding="utf-8",
    )
    default = bundled / "default"
    (default / "sections").mkdir(parents=True)
    (default / "sections/00-header.md").write_text(
        "I am the default agent.\n", encoding="utf-8"
    )
    (default / "system_prompt.md").write_text(
        '<trender type="include" path="sections/00-header.md" />\n'
        '<trender type="include" path="../_base/base_prompt.md" />\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        config_utils, "_get_bundled_dir", lambda name: bundled if name == "agents" else None
    )
    monkeypatch.setattr("kollabor_agent.agent_manager.get_bundled_agents_dir", lambda: bundled)

    installed_wrapper = home / ".kollab/agents/_base/base_prompt.md"
    installed_wrapper.parent.mkdir(parents=True)
    installed_wrapper.write_text(
        OLD_WRAPPER + "\nUser wrapper customization.\n", encoding="utf-8"
    )
    saved_header = home / ".kollab/prompt-libraries/defaults/00-header.md"
    saved_header.parent.mkdir(parents=True)
    saved_header.write_text(SHARED_HEADER, encoding="utf-8")

    config_utils.initialize_system_prompt()
    manager = AgentManager(project_path=tmp_path)
    monkeypatch.setattr(prompts, "_walker", PromptSectionWalker(agent_manager=manager))
    monkeypatch.setattr(prompts, "_store", PromptOverrideStore())
    app = FastAPI()
    app.include_router(prompts.router)
    with TestClient(app) as client:
        yield home, manager, client, installed_wrapper, saved_header


def _prompt(manager, role="coder"):
    assert manager.set_active_agent(role)
    result = manager.get_system_prompt(skip_volatile=True)
    assert result is not None
    return result


def test_seeded_upgrade_keeps_shared_header_visible_and_editable(upgrade):
    home, manager, settings, wrapper, saved_header = upgrade

    assert "User wrapper customization." in wrapper.read_text(encoding="utf-8")
    prompt = _prompt(manager)
    assert prompt.count(SHARED_HEADER) == 1
    assert "Keep my notes." in prompt
    assert "[trender error:" not in prompt
    identities = [
        line.strip()
        for line in prompt.splitlines()
        if line.strip().lower().startswith("i am ")
    ]
    assert identities == [IDENTITY]

    libraries = settings.get("/prompts/libraries").json()["libraries"]
    defaults = next(library for library in libraries if library["name"] == "defaults")
    assert [section["key"] for section in defaults["sections"]].count("shared-header") == 1
    address = "/prompts/libraries/defaults/sections/shared-header"
    assert settings.get(address).json()["content"] == SHARED_HEADER
    assert settings.put(address, json={"content": "Updated shared header."}).status_code == 200
    assert saved_header.read_text(encoding="utf-8") == "Updated shared header."
    assert _prompt(manager).count("Updated shared header.") == 1
    assert settings.delete(address).status_code == 200
    assert "Updated shared header." not in _prompt(manager)


def test_fresh_seed_supports_role_override_and_header_exclusion(upgrade, monkeypatch):
    home, _, settings, _, saved_header = upgrade
    shutil.rmtree(home / ".kollab/agents")
    config_utils.initialize_system_prompt()
    manager = AgentManager(project_path=Path.cwd())
    monkeypatch.setattr(prompts, "_walker", PromptSectionWalker(agent_manager=manager))

    prompt = _prompt(manager)
    assert prompt.count(SHARED_HEADER) == 1
    assert prompt.count("I am the coder agent.") == 1

    role_store = PromptOverrideStore(root=home / ".kollab/prompt-overrides")
    role_store.save_override("coder", "shared-header", "Coder-specific header.")
    prompt = _prompt(manager)
    assert prompt.count("Coder-specific header.") == 1
    assert SHARED_HEADER not in prompt
    assert SHARED_HEADER in _prompt(manager, "default")

    save_composition(
        "coder", {"variants": {"all": {"exclude": ["00-header"], "add": []}}}
    )
    prompt = _prompt(manager)
    assert "Coder-specific header." not in prompt
    assert prompt.count("I am the coder agent.") == 1
    assert saved_header.read_text(encoding="utf-8") == SHARED_HEADER


def test_nested_header_in_an_edited_wrapper_wins_over_upgrade_fallback(upgrade):
    _, manager, settings, wrapper, _ = upgrade
    notes = wrapper.parent / "sections/my-notes.md"
    notes.parent.mkdir(exist_ok=True)
    notes.write_text(
        'Keep my notes.\n<trender type="include" path="shared-header.md" />\n',
        encoding="utf-8",
    )
    with wrapper.open("a", encoding="utf-8") as stream:
        stream.write('<trender type="include" path="sections/my-notes.md" />\n')

    prompt = _prompt(manager)
    assert prompt.count(SHARED_HEADER) == 1
    assert "Keep my notes." in prompt
    sections = settings.get("/prompts/libraries").json()["libraries"][0]["sections"]
    assert [section["key"] for section in sections].count("shared-header") == 1


def test_missing_nested_legacy_header_uses_the_seeded_shared_header(upgrade):
    _, manager, _, wrapper, _ = upgrade
    notes = wrapper.parent / "sections/my-notes.md"
    notes.parent.mkdir(exist_ok=True)
    notes.write_text(
        'Keep my notes.\n<trender type="include" path="00-header.md" />\n',
        encoding="utf-8",
    )
    with wrapper.open("a", encoding="utf-8") as stream:
        stream.write('<trender type="include" path="sections/my-notes.md" />\n')

    prompt = _prompt(manager)
    assert prompt.count(SHARED_HEADER) == 1
    assert "Keep my notes." in prompt
    assert "[trender error:" not in prompt

