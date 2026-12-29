"""Regressions for project skill presence lookups in async engine routes (#2077)."""

import asyncio
import threading

import pytest
from kollabor_engine.routes import agents


@pytest.mark.asyncio
async def test_project_skills_listing_offloads_workspace_validation(
    monkeypatch, tmp_path
):
    loop = asyncio.get_running_loop()
    canary = threading.Event()
    observed = []
    workspace = tmp_path / "outside-home-project"
    workspace.mkdir()

    def slow_validation(_workspace):
        threading.Event().wait(0.08)
        observed.append(canary.is_set())
        return str(workspace)

    monkeypatch.setattr(agents, "folder_or_400", slow_validation)
    from kollabor_config import config_utils

    monkeypatch.setattr(config_utils, "get_bundled_skills_dir", lambda: None)
    monkeypatch.setattr(config_utils, "get_global_skills_dir", lambda: None)
    monkeypatch.setattr(config_utils, "get_local_skills_dir", lambda _project: None)
    loop.call_later(0.01, canary.set)

    await agents.list_skills(workspace=str(workspace))

    assert observed and all(observed), (
        "project skills presence lookup blocked event-loop callbacks"
    )
