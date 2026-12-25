"""Agent type usage includes definitions, live sessions and team seats (#3050)."""

import json
from types import SimpleNamespace

import pytest
from kollabor_engine.routes import agent_types, sessions

from kollabor_agent import agent_manager
from plugins.hub import rosters


@pytest.mark.asyncio
async def test_type_list_counts_all_visible_uses(tmp_path, monkeypatch):
    root = tmp_path / "agents"
    for name, metadata in {"coder": {}, "analyst": {"type": "research"}}.items():
        role = root / name
        role.mkdir(parents=True)
        (role / "system_prompt.md").write_text("role", encoding="utf-8")
        (role / "agent.json").write_text(json.dumps(metadata), encoding="utf-8")

    class Manager:
        def __init__(self, project_path=None):
            pass

        def agent_tiers(self):
            return [("bundled", root)]

        def find_agent_dir(self, name):
            path = root / name
            return (path, "bundled") if path.is_dir() else None

    monkeypatch.setattr(agent_manager, "AgentManager", Manager)
    slugs = ["coder", "analyst", "research", "unused"]
    monkeypatch.setattr(agent_types, "_store", lambda: SimpleNamespace(list=lambda: [
        dict(slug=s, name=s, description="", version=1, updated_at="") for s in slugs
    ]))
    def member(agent):
        return SimpleNamespace(agent=agent, persona=SimpleNamespace(agent=""))
    persona_member = SimpleNamespace(agent="", persona=SimpleNamespace(agent="coder"))
    monkeypatch.setattr(rosters, "load_library", lambda folder: SimpleNamespace(teams={
        "team": SimpleNamespace(members=[member("coder"), persona_member, member("analyst")])
    }))

    async def live_sessions():
        return {"sessions": [{"agent": "coder"}, {"agent": "analyst"}]}

    monkeypatch.setattr(sessions, "list_sessions", live_sessions)
    result = await agent_types.list_agent_types(None)
    counts = {item["slug"]: item["agents"] for item in result["types"]}
    assert counts == {"coder": 4, "analyst": 0, "research": 3, "unused": 0}
