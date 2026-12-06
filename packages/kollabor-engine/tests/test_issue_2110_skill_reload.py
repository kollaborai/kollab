"""Definition edits reload the skill list in matching running chats (#2110)."""

import json
from types import SimpleNamespace

import pytest

from kollabor_agent.agent_manager import AgentManager
from kollabor_engine.routes.agents import put_agent_definition
from kollabor.state.local import LocalStateService


@pytest.mark.asyncio
async def test_definition_save_reloads_matching_running_chat_skills(
    tmp_path, monkeypatch
):
    home = tmp_path / "home"
    workspace = tmp_path / "workspace"
    home.mkdir()
    workspace.mkdir()
    monkeypatch.setenv("HOME", str(home))

    agents = workspace / ".kollab" / "agents"
    agent_dir = agents / "writer"
    agent_dir.mkdir(parents=True)
    (agent_dir / "system_prompt.md").write_text("writer prompt", encoding="utf-8")
    (agent_dir / "agent.json").write_text(
        json.dumps({"skills": ["debugging", "code-review"]}), encoding="utf-8"
    )
    manager = AgentManager(project_path=workspace)
    assert manager.set_active_agent("writer")
    assert manager.load_skill("code-review")

    state = LocalStateService(
        llm_service=None, profile_manager=None, agent_manager=manager
    )

    session = SimpleNamespace(
        agent="writer",
        workspace=str(workspace),
        device="",
        alive=True,
        state=state,
    )
    from kollabor_engine import server

    monkeypatch.setattr(server, "get_session_registry", lambda: {"session-1": session})

    response = await put_agent_definition(
        "writer",
        {
            "skills": ["code-review"],
            "scope": "project",
            "workspace": str(workspace),
        },
    )

    assert response["skills"] == ["code-review"]
    active = manager.get_active_agent()
    assert set(active.skills) == {"code-review"}
    assert active.active_skills == ["code-review"]
