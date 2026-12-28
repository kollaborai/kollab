"""Check Connection on a saved Profile also offers to install a missing built-in adapter (#2667)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from kollabor.llm.acp_bridge import ACPError, ACPRunner


@pytest.fixture
def routes(monkeypatch, tmp_path):
    import kollabor_engine.routes.profiles as module

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    return module


def _saved(command):
    return SimpleNamespace(
        command=command, cwd=None, workspace=None, env={}, pass_env=(), session_mode=None,
        get_provider=lambda: "acp",
    )


@pytest.mark.asyncio
async def test_saved_profile_check_marks_builtin_adapter_installable(routes, monkeypatch):
    async def missing(_runner):
        raise ACPError("ACP adapter executable not found: claude-agent-acp")

    monkeypatch.setattr(ACPRunner, "start", missing)
    profiles = {"Claude Code": _saved(["claude-agent-acp"]), "Mine": _saved(["my-own-acp"])}
    monkeypatch.setattr(
        routes, "_get_profile_manager", lambda: SimpleNamespace(get_profile=profiles.get)
    )

    result = await routes.test_profile("Claude Code")
    assert result["error"] == "adapter_not_found"
    assert result["installable"] == "claude-code"

    custom = await routes.test_profile("Mine")
    assert "installable" not in custom
