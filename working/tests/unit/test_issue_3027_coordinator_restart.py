"""Coordinator startup waits for a previous identity holder to exit (#3027)."""

from argparse import Namespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.runtime import AgentRuntime
from plugins.hub.plugin import HubPlugin


def _startup(monkeypatch):
    plugin = HubPlugin(event_bus=MagicMock())
    plugin._cli_args = Namespace(as_identity=None, attach=None)
    plugin._identity = AgentRuntime(name="default")
    plugin._election = MagicMock()
    plugin._election.try_become_coordinator.return_value = True
    plugin._presence = MagicMock()
    holder = AgentRuntime(name="koordinator", identity="koordinator")
    holder.pid = 12345
    holder.socket_path = "old.sock"
    plugin._presence.publish.side_effect = RuntimeError("stop after assignment")
    plugin.config = None
    plugin.event_bus.get_service.return_value = None
    monkeypatch.setattr("plugins.hub.plugin.AgentMessenger.ping_agent", AsyncMock(return_value=False))
    monkeypatch.setattr("plugins.hub.presence._owner_gone", lambda agent: False)
    monkeypatch.setattr("plugins.hub.plugin.asyncio.sleep", AsyncMock())
    return plugin, holder


@pytest.mark.asyncio
async def test_coordinator_retries_live_looking_previous_holder(monkeypatch):
    plugin, holder = _startup(monkeypatch)
    plugin._presence.discover_agents.side_effect = [[], [holder], []]

    await plugin._start_hub()

    assert plugin._identity.identity == "koordinator"
    assert plugin._identity.is_coordinator
    plugin._presence.publish.assert_called_once()
    plugin._presence.cleanup_agent.assert_not_called()


@pytest.mark.asyncio
async def test_live_holder_is_not_displaced_or_silently_demoted(monkeypatch, caplog):
    plugin, holder = _startup(monkeypatch)
    plugin._presence.discover_agents.return_value = [holder]
    monkeypatch.setattr(
        "plugins.hub.plugin.AgentMessenger.ping_agent",
        AsyncMock(return_value=True),
    )

    await plugin._start_hub()

    assert plugin._identity.identity != "lapis"
    plugin._presence.publish.assert_not_called()
    plugin._presence.cleanup_agent.assert_not_called()
    plugin._election.release.assert_called_once()
    assert "koordinator" in caplog.text


@pytest.mark.asyncio
async def test_gone_holder_with_fresh_record_is_cleaned(monkeypatch):
    plugin, holder = _startup(monkeypatch)
    plugin._presence.discover_agents.side_effect = [[], [holder]]
    monkeypatch.setattr("plugins.hub.presence._owner_gone", lambda agent: True)
    plugin._presence.cleanup_agent.return_value = True

    await plugin._start_hub()

    assert plugin._identity.identity == "koordinator"
    plugin._presence.cleanup_agent.assert_called_once_with(holder)
