"""Global definition saves ignore chats shadowed by a project agent (#2110)."""

from types import SimpleNamespace

import pytest
from kollabor_engine.routes.agents import _reload_definition_in_running_sessions


@pytest.mark.asyncio
async def test_global_save_does_not_count_remote_project_override(monkeypatch, tmp_path):
    from kollabor_engine import server

    class State:
        async def get_active_agent(self):
            return SimpleNamespace(source="local")

    session = SimpleNamespace(
        alive=True,
        agent="writer",
        daemon=None,
        device="remote-device",
        workspace=str(tmp_path / "project"),
        state=State(),
    )
    monkeypatch.setattr(server, "get_session_registry", lambda: {"remote": session})

    failed, skipped = await _reload_definition_in_running_sessions(
        "writer", "global", tmp_path
    )

    assert not failed
    assert skipped == 0
