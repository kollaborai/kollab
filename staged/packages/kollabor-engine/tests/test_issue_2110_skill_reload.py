"""Definition edits reload skills without losing engine-composed prompt sections (#2110)."""

import json
from types import SimpleNamespace

import pytest
from kollabor_engine.routes.agents import put_agent_definition
from kollabor_engine.routes.sessions import _resolve_agent

from kollabor.state.local import LocalStateService
from kollabor_agent.agent_manager import AgentManager
from kollabor_agent.agent_types import AgentTypeStore


class _LLMService:
    def __init__(self, agent_manager):
        self.agent_manager = agent_manager
        self.system_prompt = "launch prompt"

    def set_system_prompt_content(self, content):
        self.system_prompt = content

    def rebuild_system_prompt(self):
        # This daemon-side build has no access to engine type-section composition.
        active = self.agent_manager.get_active_agent()
        self.system_prompt = active.system_prompt


@pytest.mark.asyncio
async def test_definition_save_recomposes_typed_chat_prompt_and_counts_remote_skip(
    tmp_path, monkeypatch
):
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))

    type_data = AgentTypeStore(root=home / ".kollab" / "agent-types").create(
        "Writer Type",
        "",
        section_order=["voice"],
        enabled_sections=["voice"],
        tools=["*"],
        skills=[],
        sections=[{"id": "voice", "title": "Voice", "text": "TYPE SECTION"}],
    )
    agent_dir = workspace / ".kollab" / "agents" / "writer"
    agent_dir.mkdir(parents=True)
    (agent_dir / "system_prompt.md").write_text("ROLE PROMPT", encoding="utf-8")
    (agent_dir / "agent.json").write_text(
        json.dumps({"type": type_data["slug"], "skills": ["debugging", "code-review"]}),
        encoding="utf-8",
    )

    manager = AgentManager(project_path=workspace)
    assert manager.set_active_agent("writer")
    assert manager.load_skill("code-review")
    llm = _LLMService(manager)
    state = LocalStateService(
        llm_service=llm, profile_manager=None, agent_manager=manager
    )
    local_session = SimpleNamespace(
        agent="writer",
        workspace=str(workspace),
        device="",
        alive=True,
        profile=SimpleNamespace(provider="openai"),
        system_prompt="OLD ROLE PROMPT\nOLD TYPE SECTION",
        state=state,
    )
    remote_session = SimpleNamespace(
        agent="writer",
        workspace=str(workspace),
        device="remote-device",
        alive=True,
        profile=SimpleNamespace(provider="openai"),
        system_prompt="REMOTE PROMPT",
        state=state,
    )

    from kollabor_engine import server

    monkeypatch.setattr(
        server,
        "get_session_registry",
        lambda: {"local": local_session, "remote": remote_session},
    )

    response = await put_agent_definition(
        "writer",
        {
            "skills": ["code-review"],
            "scope": "project",
            "workspace": str(workspace),
        },
    )

    assert response["skills"] == ["code-review"]
    assert response["reload_skipped"] == 1
    installed = _resolve_agent("writer", str(workspace), provider_id="openai")
    assert "TYPE SECTION" in installed["system_prompt"]
    assert "OLD" not in installed["system_prompt"]
    assert local_session.system_prompt == installed["system_prompt"]
    active = manager.get_active_agent()
    assert set(active.skills) == {"code-review"}
    assert active.active_skills == ["code-review"]
