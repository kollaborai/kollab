"""Skill discovery and active instructions survive compact agent directories."""

from types import SimpleNamespace

from kollabor_agent.agent_manager import Agent, AgentManager, Skill


def test_current_skills_and_other_agent_discovery(monkeypatch, tmp_path):
    monkeypatch.setenv("KOLLAB_HUB_SOLO", "1")
    shared = Skill(name="shared", description="shared skill", source="global")
    required = Skill(name="required", content="Required instructions")
    other = Skill(name="other-role-only", description="other role skill")
    current = Agent(
        name="coder", directory=tmp_path,
        system_prompt='<trender type="agents_list" />',
        skills={"shared": shared, "required": required},
        active_skills=["required"],
    )
    custom = Agent(name="custom", directory=tmp_path, system_prompt="",
                   skills={"shared": shared, "other-role-only": other})
    manager = AgentManager.__new__(AgentManager)
    manager._agents = {"coder": current, "custom": custom}
    manager._agents_loaded = True
    manager._active_agent_name = "coder"
    manager.project_path = tmp_path
    prompt = current.get_full_system_prompt(agent_manager=manager)
    assert "Required instructions" in prompt
    assert "shared skill" in prompt
    assert "other-role-only" not in prompt
    assert {s.name for s in manager.list_skills("custom")} == {"shared", "other-role-only"}
    assert manager.list_skills("missing") == []
    assert current.active_skills == ["required"]


def test_empty_agent_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("KOLLAB_HUB_SOLO", "1")
    agent = Agent(name="coder", directory=tmp_path,
                  system_prompt='<trender type="agents_list" />')
    manager = SimpleNamespace(list_agents=lambda: [], project_path=tmp_path)
    assert "[No agents available]" in agent.get_full_system_prompt(agent_manager=manager)
