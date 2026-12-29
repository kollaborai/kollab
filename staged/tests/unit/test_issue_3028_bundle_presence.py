"""Regression coverage for hub bundle identity reconciliation."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.runtime import AgentRuntime
from plugins.hub.plugin import HubPlugin
from plugins.hub.presence import PresenceManager


@pytest.mark.asyncio
@pytest.mark.parametrize("use_state_service", [True, False])
async def test_reconciled_bundle_updates_published_presence(
    tmp_path, monkeypatch, use_state_service
):
    monkeypatch.setattr("plugins.hub.presence.get_presence_dir", lambda: tmp_path)
    bundles = {
        "koordinator": SimpleNamespace(display_name="Koordinator", division="Operations"),
        "coder": SimpleNamespace(display_name="", division=""),
    }
    manager = SimpleNamespace(
        set_active_agent=lambda name: name in bundles,
        get_agent=lambda name: bundles.get(name),
    )
    state = SimpleNamespace(set_agent=AsyncMock()) if use_state_service else None
    services = {"state_service": state, "agent_manager": manager}
    plugin = HubPlugin(event_bus=SimpleNamespace(get_service=services.get))
    plugin._identity = AgentRuntime(name="default", display_name="Default", division="Old")
    plugin._presence = PresenceManager(plugin._identity)
    plugin._presence.publish()
    presence_file = tmp_path / f"{plugin._identity.agent_id}.json"

    for bundle, display_name, division in [
        ("koordinator", "Koordinator", "Operations"),
        ("koordinator", "Koordinator", "Operations"),
        ("coder", "", ""),
    ]:
        await plugin._reconcile_agent_bundle(bundle)
        record = json.loads(presence_file.read_text())
        assert plugin._identity.display_name == display_name
        assert record["agent_name"] == bundle
        assert record["display_name"] == display_name
        assert record["division"] == division
