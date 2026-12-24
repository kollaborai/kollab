"""Agent creation must keep user supplied names inside the agents directory."""

from kollabor_agent.agent_manager import AgentManager


def test_create_agent_rejects_names_that_are_not_single_path_components(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    outside = tmp_path / "escaped"
    manager = AgentManager(project_path=project)

    for name in ("../../../escaped", "nested/agent", r"nested\agent", "..", "."):
        assert manager.create_agent(name, system_prompt="probe") is None

    assert not outside.exists()
    assert list((project / ".kollab" / "agents").glob("**/system_prompt.md")) == []


def test_create_agent_keeps_valid_name_inside_agents_directory(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    manager = AgentManager(project_path=project)

    created = manager.create_agent("research-helper", system_prompt="probe")

    assert created is not None
    assert (project / ".kollab" / "agents" / "research-helper" / "system_prompt.md").is_file()
