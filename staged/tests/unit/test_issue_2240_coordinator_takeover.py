"""A folder's agents take over the coordinator role its coordinator left (#2240).

Join codes need the coordinator. Before this fix only hub start and leaving
solo ran the election, so a folder whose coordinator exited had none.
"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from plugins.hub import coordinator as coord
from plugins.hub.plugin import HubPlugin


@pytest.fixture
def hub_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(coord, "get_hub_dir", lambda: tmp_path)
    return tmp_path


def _identity(name, pid, *, solo=False):
    return SimpleNamespace(
        agent_id=name, identity=name, pid=pid, is_coordinator=False, session_log="session", socket_path="", solo=solo
    )


def _plugin(identity):
    plugin = HubPlugin()
    plugin._identity = identity
    plugin._election = coord.CoordinatorElection()
    return plugin


async def _one_heartbeat(plugin, monkeypatch):
    async def no_agents():
        return None

    plugin._presence = SimpleNamespace(
        heartbeat=lambda: None, discover_agents_async=no_agents, get_roster_summary=lambda: {}
    )
    plugin._socket_server = None
    plugin._refresh_presence_model = lambda: None
    plugin._publish_state_snapshot = lambda: None
    plugin._coordinator_cleanup = AsyncMock()
    beats = 0

    async def sleep(_interval):
        nonlocal beats
        beats += 1
        if beats > 1:
            raise asyncio.CancelledError

    monkeypatch.setattr(asyncio, "sleep", sleep)
    await plugin._heartbeat_loop(1)  # the loop ends on the cancel


@pytest.mark.asyncio
async def test_a_remaining_agent_takes_the_role_on_its_next_heartbeat(hub_dir, monkeypatch):
    first = coord.CoordinatorElection()
    assert first.try_become_coordinator(_identity("lapis", 101))
    survivor = _plugin(_identity("koordinator", 202))

    await _one_heartbeat(survivor, monkeypatch)
    assert survivor._identity.is_coordinator is False  # lapis still holds it

    first.release()
    await _one_heartbeat(survivor, monkeypatch)

    assert survivor._identity.is_coordinator is True
    survivor._coordinator_cleanup.assert_awaited()
    state = json.loads((hub_dir / "state.json").read_text())
    assert (state["coordinator_pid"], state["coordinator_identity"]) == (202, "koordinator")
    survivor._election.release()


@pytest.mark.asyncio
async def test_a_solo_agent_never_takes_the_role(hub_dir, monkeypatch):
    solo = _plugin(_identity("onyx", 303, solo=True))

    await _one_heartbeat(solo, monkeypatch)

    assert solo._identity.is_coordinator is False
    assert not (hub_dir / "state.json").exists()
