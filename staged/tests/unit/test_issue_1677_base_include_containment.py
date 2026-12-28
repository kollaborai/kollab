"""Shared agent base includes must stay inside their agent tier."""


from kollabor_ai.prompt_renderer import PromptRenderer


def test_base_include_does_not_read_symlink_outside_agent_tiers(tmp_path, monkeypatch):
    tier = tmp_path / "agents"
    agent = tier / "custom"
    agent.mkdir(parents=True)
    outside = tmp_path / "outside.md"
    outside.write_text("SECRET OUTSIDE AGENT TIERS", encoding="utf-8")
    base = tier / "_base"
    base.mkdir()
    (base / "base_prompt.md").symlink_to(outside)
    (agent / "system_prompt.md").write_text(
        '<trender type="include" path="../_base/base_prompt.md" />',
        encoding="utf-8",
    )

    from kollabor_config import config_utils

    monkeypatch.setattr(config_utils, "get_agent_tier_dirs", lambda _project: [tier])
    manager = type("AgentManagerStub", (), {"project_path": tmp_path})()
    renderer = PromptRenderer(base_path=agent, agent_manager=manager)

    result = renderer.render((agent / "system_prompt.md").read_text(encoding="utf-8"))

    assert "SECRET OUTSIDE AGENT TIERS" not in result
