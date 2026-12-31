"""Startup directories must not repeat other agents' skill inventories."""

from pathlib import Path
from types import SimpleNamespace

from kollabor_agent.agent_manager import Agent, Skill


def test_shared_skill_catalog_is_not_repeated_in_startup(monkeypatch, tmp_path):
    monkeypatch.setenv("KOLLAB_HUB_SOLO", "1")
    skills = {
        f"synthetic-skill-{i:03}": Skill(name=f"synthetic-skill-{i:03}")
        for i in range(164)
    }
    agents = [
        Agent(name=f"role-{i:02}", directory=tmp_path, system_prompt="",
              skills=skills, description="A role")
        for i in range(32)
    ]
    current = Agent(
        name="coder", directory=tmp_path,
        system_prompt='<trender type="agents_list" />', skills=skills,
    )
    manager = SimpleNamespace(list_agents=lambda: agents, project_path=Path(tmp_path))
    prompt = current.get_full_system_prompt(agent_manager=manager)
    directory = prompt.split("available skills", 1)[0]
    assert "**role-00**" in directory and "**role-31**" in directory
    assert "synthetic-skill-000" not in directory
    assert prompt.count("synthetic-skill-000") == 1
    assert len(directory) < 2500
