"""A persistent stale coordinator record cannot block a restart (#3027)."""

from argparse import Namespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor_agent.runtime import AgentRuntime
from plugins.hub.plugin import HubPlugin


@pytest.mark.asyncio
async def test_coordinator_retains_identity_for_persistent_previous_holder(monkeypatch):
    plugin = HubPlugin(event_bus=MagicMock())
    plugin._cli_args = Namespace(as_identity=None, attach=None)
    plugin._identity = AgentRuntime(name="default")
    plugin._election = MagicMock()
    plugin._election.try_become_coordinator.return_value = True
    plugin._presence = MagicMock()
    plugin._presence.publish.side_effect = RuntimeError("stop after identity claim")
    holder = AgentRuntime(name="koordinator", identity="koordinator")
    holder.pid = 12345
    plugin._presence.discover_agents.return_value = [holder]
    plugin._presence.cleanup_agent.return_value = False
    plugin.config = None
    plugin.event_bus.get_service.return_value = None
    monkeypatch.setattr(
        "plugins.hub.plugin.AgentMessenger.ping_agent",
        AsyncMock(return_value=False),
    )
    monkeypatch.setattr("plugins.hub.presence._owner_gone", lambda agent: True)
    monkeypatch.setattr("plugins.hub.plugin.asyncio.sleep", AsyncMock())

    await plugin._start_hub()

    assert plugin._identity.identity == "koordinator"
    assert plugin._identity.is_coordinator
    plugin._presence.publish.assert_called_once()
    plugin._election.release.assert_not_called()
    plugin._presence.cleanup_agent.assert_called_with(holder)
