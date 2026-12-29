"""Repository maintainer assets are project-local, not shipped defaults."""

from pathlib import Path

from kollabor_agent.agent_manager import AgentManager
from plugins.hub import rosters

ROOT = Path(__file__).resolve().parents[2]
ROLES = {"community", "maintainer", "pr-shepherd", "release-planner", "triager"}
SKILLS = {"oss-maintainers", "backlog-health", "github-triage", "pr-shepherding", "release-planning", "community-care"}


def test_maintainer_assets_are_local_to_this_project(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(rosters, "get_config_directory", lambda: tmp_path / "config")
    local = AgentManager(project_path=ROOT)
    elsewhere = AgentManager(project_path=tmp_path)
    for name in ROLES:
        assert local.find_agent_dir(name)[1] == "local"
        assert elsewhere.find_agent_dir(name) is None
        agent = local.get_agent(name)
        assert agent is not None
        assert agent._agent_ref.system_prompt
        assert all(local.skill_library.get_skill(skill) for skill in agent._agent_ref.default_skills)
    for name in SKILLS:
        assert local.skill_library.get_skill(name).source == "local"
        assert elsewhere.skill_library.get_skill(name) is None
    library = rosters.load_library(ROOT)
    other_library = rosters.load_library(tmp_path)
    assert library.rosters["oss-crew"].source == "project"
    assert library.teams["open-source"].source == "project"
    assert len(library.teams["open-source"].members) == 5
    assert "oss-crew" not in other_library.rosters
    assert "open-source" not in other_library.teams
