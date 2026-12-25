"""Agent bundle metadata filesystem checks must stay off the engine loop."""

import threading
from pathlib import Path

import pytest
from kollabor_engine.routes import agents


@pytest.mark.asyncio
async def test_get_agent_definition_keeps_metadata_stat_off_event_loop(monkeypatch):
    main_thread = threading.get_ident()
    checked_on_loop = []
    original_exists = Path.exists

    def slow_metadata_stat(path):
        if path.name == "agent.json":
            threading.Event().wait(0.08)
            checked_on_loop.append(threading.get_ident() == main_thread)
        return original_exists(path)

    monkeypatch.setattr(Path, "exists", slow_metadata_stat)

    await agents.get_agent_definition("default", None)

    assert checked_on_loop and not any(checked_on_loop), (
        "agent metadata stat ran on the event-loop thread"
    )


@pytest.mark.asyncio
async def test_list_agent_pool_keeps_roster_scan_off_event_loop(monkeypatch, tmp_path):

    main_thread = threading.get_ident()
    checked_on_loop = []

    def slow_roster_scan(_folder):
        threading.Event().wait(0.08)
        checked_on_loop.append(threading.get_ident() == main_thread)
        return []

    monkeypatch.setattr(agents, "folder_or_400", lambda _folder: str(tmp_path))
    monkeypatch.setattr(agents, "pool_identities", slow_roster_scan)
    monkeypatch.setattr(agents._bridge, "get_agents", lambda **_kwargs: [])
    monkeypatch.setattr(agents, "ran_in", lambda _folder: {})

    await agents.list_agent_pool(refresh=False, workspace="", scope="folder")

    assert checked_on_loop and not any(checked_on_loop), (
        "agent roster scan ran on the event-loop thread"
    )
