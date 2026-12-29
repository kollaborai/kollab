"""Agent type prompt composition contract for #2050."""

import json
import logging
from enum import Enum
from pathlib import Path
from types import SimpleNamespace

import pytest

from kollabor_agent.agent_manager import Agent, AgentManager
from kollabor_agent.agent_types import AgentTypeStore
from kollabor_ai.prompt_renderer import PromptRenderer
from kollabor_ai.system_prompt_builder import SystemPromptBuilder
from kollabor_config.config_utils import get_bundled_agents_dir, get_config_directory


@pytest.fixture(autouse=True)
def no_hub(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    for key in ("KOLLAB_HUB_ENABLED", "KOLLAB_HUB_SOLO", "KOLLAB_HUB_DISABLED", "KOLLAB_NO_HUB"):
        monkeypatch.setenv(key, "")


def write_type(home: Path, *, enabled=None, tools=None, skills=None):
    folder = home / ".kollab" / "agent-types" / "analyst"
    snapshot = folder / "versions" / "1"
    sections = snapshot / "sections"
    sections.mkdir(parents=True)
    data = {
        "name": "Analyst",
        "description": "",
        "version": 1,
        "updated_at": "2026-12-05T00:00:00Z",
        "section_order": ["first", "second"],
        "enabled_sections": enabled if enabled is not None else ["first", "second"],
        "tools": tools if tools is not None else ["type-tool"],
        "skills": skills if skills is not None else ["type-skill"],
    }
    (snapshot / "type.json").write_text(json.dumps(data), encoding="utf-8")
    (folder / "current").write_text("1\n", encoding="ascii")
    (sections / "first.md").write_text("---\ntitle: First\n---\nFIRST BASE\n", encoding="utf-8")
    (sections / "second.md").write_text("---\ntitle: Second\n---\nSECOND BASE\n", encoding="utf-8")
    (sections / "second@openai.md").write_text("---\ntitle: Second\n---\nSECOND OPENAI\n", encoding="utf-8")
    return folder


def write_agent(root: Path, name="writer", metadata=None):
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "system_prompt.md").write_text(
        'ROLE\n<trender type="include" path="../_base/role.md" />\n', encoding="utf-8"
    )
    base = root / "_base" / "role.md"
    base.parent.mkdir(parents=True, exist_ok=True)
    base.write_text("RENDERED ROLE INCLUDE\n", encoding="utf-8")
    if metadata is not None:
        (folder / "agent.json").write_text(json.dumps(metadata), encoding="utf-8")
    return folder


def load(root: Path, name="writer"):
    manager = AgentManager(project_path=root.parent.parent)
    agent = Agent.from_directory(root / name, source="global", skill_library=manager.skill_library)
    return manager, agent


def test_type_sections_are_inserted_in_order_with_provider_variant(tmp_path):
    write_type(tmp_path)
    root = tmp_path / ".kollab" / "agents"
    write_agent(root, metadata={"type": "analyst"})
    manager, agent = load(root)

    prompt = agent.get_full_system_prompt(agent_manager=manager, provider_id="openai")

    assert prompt.index("RENDERED ROLE INCLUDE") < prompt.index("FIRST BASE")
    assert prompt.index("FIRST BASE") < prompt.index("SECOND OPENAI")
    assert "SECOND BASE" not in prompt


def test_nonmatching_provider_uses_base_text(tmp_path):
    write_type(tmp_path)
    root = tmp_path / ".kollab" / "agents"
    write_agent(root, metadata={"type": "analyst"})
    manager, agent = load(root)

    prompt = agent.get_full_system_prompt(agent_manager=manager, provider_id="anthropic")

    assert "SECOND BASE" in prompt
    assert "SECOND OPENAI" not in prompt


def test_untyped_prompt_and_bundled_agent_are_unchanged(tmp_path, monkeypatch):
    # Keep command output stable so this compares prompt composition only.
    monkeypatch.setattr(PromptRenderer, "_execute_command", lambda self, command: "fixed output")
    monkeypatch.chdir(tmp_path)
    bundled = get_bundled_agents_dir() / "default"
    original = Agent.from_directory(bundled, source="bundled").get_full_system_prompt()
    agent = Agent.from_directory(bundled, source="bundled")
    current = agent.get_full_system_prompt(provider_id="openai")
    assert current == original


def test_empty_override_selects_none_and_override_renders_in_type_order(tmp_path):
    write_type(tmp_path)
    root = tmp_path / ".kollab" / "agents"
    write_agent(root, "none", {"type": "analyst", "sections": []})
    write_agent(root, "only-second", {"type": "analyst", "sections": ["second"]})
    manager, none = load(root, "none")
    _, selected = load(root, "only-second")

    assert "FIRST BASE" not in none.get_full_system_prompt(agent_manager=manager)
    prompt = selected.get_full_system_prompt(agent_manager=manager)
    assert "SECOND BASE" in prompt
    assert "FIRST BASE" not in prompt


def test_section_text_is_not_rendered_as_template(tmp_path, monkeypatch):
    type_dir = write_type(tmp_path)
    section = type_dir / "versions" / "1" / "sections" / "first.md"
    section.write_text('---\ntitle: First\n---\n<trender type="include" path="x" />\n', encoding="utf-8")
    root = tmp_path / ".kollab" / "agents"
    write_agent(root, metadata={"type": "analyst"})
    manager, agent = load(root)

    prompt = agent.get_full_system_prompt(agent_manager=manager)

    assert '<trender type="include" path="x" />' in prompt


def test_missing_type_falls_back_to_untyped_and_warns_once(tmp_path, caplog):
    write_type(tmp_path)
    root = tmp_path / ".kollab" / "agents"
    write_agent(root, metadata={"type": "analyst"})
    manager, agent = load(root)
    import shutil

    shutil.rmtree(tmp_path / ".kollab" / "agent-types" / "analyst")
    with caplog.at_level(logging.WARNING):
        prompt = agent.get_full_system_prompt(agent_manager=manager)

    assert "FIRST BASE" not in prompt
    assert sum("Agent type 'analyst' is missing" in record.message for record in caplog.records) == 1


def test_type_tool_and_skill_defaults_apply_only_when_agent_omits_fields(tmp_path, monkeypatch):
    write_type(tmp_path)
    root = tmp_path / ".kollab" / "agents"
    write_agent(root, "defaults", {"type": "analyst"})
    write_agent(root, "explicit", {"type": "analyst", "tools": ["agent-tool"], "skills": []})
    manager = AgentManager(project_path=tmp_path)
    specs = []

    def resolve(spec):
        specs.append(spec)
        return {}

    monkeypatch.setattr(manager.skill_library, "get_skills_for_agent", resolve)
    defaults = Agent.from_directory(root / "defaults", skill_library=manager.skill_library)
    explicit = Agent.from_directory(root / "explicit", skill_library=manager.skill_library)

    assert defaults.agent_type == "analyst"
    assert defaults.tools == ["type-tool"]
    assert explicit.tools == ["agent-tool"]
    assert specs == [["type-skill"]]


def test_cached_agent_picks_up_published_type_defaults(tmp_path):
    write_type(tmp_path, skills=["code-review"])
    root = tmp_path / ".kollab" / "agents"
    write_agent(root, metadata={"type": "analyst"})
    manager = AgentManager(project_path=tmp_path)
    assert manager.set_active_agent("writer")
    initial = manager.get_active_agent()
    assert initial is not None and initial.tools == ["type-tool"]
    assert list(initial.skills) == ["code-review"]
    assert (get_config_directory() / "agent_metadata.cache").is_file()

    store = AgentTypeStore(tmp_path / ".kollab" / "agent-types")
    current = store.get("analyst")
    current.update(base_version=1, tools=["new-tool"], skills=["debugging"])
    store.save("analyst", current)

    reloaded = AgentManager(project_path=tmp_path).get_agent("writer")

    assert reloaded is not None
    assert reloaded.tools == ["new-tool"]
    assert list(reloaded.skills) == ["debugging"]
    assert reloaded.agent_type == "analyst"


def test_typed_agent_gets_second_render_and_keeps_section_bodies_raw(tmp_path):
    profile = SimpleNamespace(name="active-profile", provider="openai")

    class Profiles:
        def get_active_profile(self):
            return profile

    class Agents:
        active_agent_name = "writer"

        def __init__(self, typed_prompt, active):
            self.typed_prompt = typed_prompt
            self.active = active

        def get_system_prompt(self, **kwargs):
            prompt = self.typed_prompt
            prefix = kwargs.get("type_section_placeholder_prefix")
            if prefix:
                for index, body in enumerate(
                    getattr(self.active, "type_section_bodies", [])
                ):
                    prompt = prompt.replace(body, f"{prefix}{index}__")
            return prompt

        def get_active_agent(self):
            return self.active

    def render(prompt, **kwargs):
        active_profile = kwargs["profile_manager"].get_active_profile()
        return prompt.replace('<trender type="active_llm" />', active_profile.name).replace(
            '<trender type="include" path="x" />', "EXPANDED INCLUDE"
        )

    config = SimpleNamespace(get=lambda key, default=None: False)
    active = SimpleNamespace(directory=tmp_path, type_snapshot_loaded=True, type_section_bodies=[])
    typed_no_sections = Agents('ROLE\n<trender type="active_llm" />\n', active)
    untyped = Agents(
        'ROLE\n<trender type="active_llm" />\n',
        SimpleNamespace(directory=tmp_path, type_snapshot_loaded=False),
    )
    utils = {"render_system_prompt": render}

    typed_prompt = SystemPromptBuilder(config, typed_no_sections, utils, Profiles()).build()
    untyped_prompt = SystemPromptBuilder(config, untyped, utils, Profiles()).build()
    assert typed_prompt == untyped_prompt
    assert "active-profile" in typed_prompt

    section_text = '<trender type="include" path="x" />'
    active_with_section = SimpleNamespace(
        directory=tmp_path,
        type_snapshot_loaded=True,
        type_section_bodies=[section_text],
    )
    typed_with_section = Agents(
        f'ROLE\n<trender type="active_llm" />\n{section_text}\n', active_with_section
    )
    composed = SystemPromptBuilder(config, typed_with_section, utils, Profiles()).build()
    assert composed == untyped_prompt.replace("active-profile\n", f"active-profile\n{section_text}\n")


def test_enum_provider_selects_matching_agent_type_variant(tmp_path):
    class Provider(Enum):
        OPENAI = "openai"

    write_type(tmp_path)
    root = tmp_path / ".kollab" / "agents"
    write_agent(root, metadata={"type": "analyst"})
    manager, agent = load(root)

    class Profiles:
        def get_active_profile(self):
            return SimpleNamespace(provider=Provider.OPENAI)

    builder = SystemPromptBuilder(
        SimpleNamespace(get=lambda key, default=None: False),
        manager,
        profile_manager=Profiles(),
    )
    assert manager.set_active_agent("writer")
    prompt = builder.build()

    assert "SECOND OPENAI" in prompt
    assert "SECOND BASE" not in prompt


def test_empty_type_tools_default_allows_no_tools(tmp_path):
    write_type(tmp_path, tools=[])
    root = tmp_path / ".kollab" / "agents"
    write_agent(root, "defaults", {"type": "analyst"})

    agent = Agent.from_directory(root / "defaults")

    assert agent is not None
    assert agent.tools == []
