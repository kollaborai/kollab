"""Detached Hub children report their final result to the spawning identity."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from kollabor_agent.runtime import AgentRuntime
from plugins.hub.plugin import HubPlugin


@pytest.mark.asyncio
async def test_final_detached_response_is_reported_to_parent_identity():
    plugin = HubPlugin()
    plugin._identity = AgentRuntime(
        name="worker",
        identity="worker-1",
        agent_id="worker-1-agent",
        parent_identity="koordinator",
    )
    plugin._route_message = AsyncMock(return_value=[])
    plugin._maybe_route_to_coordinator = AsyncMock()

    await plugin._parse_hub_messages(
        {
            "response_text": "The task is complete.",
            "clean_response": "The task is complete.",
            "turn_completed": True,
        }
    )

    message = plugin._route_message.await_args.args[0]
    assert message.to == "koordinator"
    assert message.content.endswith("The task is complete.")
    assert message.metadata["detached_result"] is True
    assert message.metadata["task_report"] is True


@pytest.mark.asyncio
async def test_incomplete_detached_response_does_not_report_result():
    plugin = HubPlugin()
    plugin._identity = AgentRuntime(
        name="worker",
        identity="worker-1",
        agent_id="worker-1-agent",
        parent_identity="koordinator",
    )
    plugin._route_message = AsyncMock(return_value=[])
    plugin._maybe_route_to_coordinator = AsyncMock()

    await plugin._parse_hub_messages(
        {
            "response_text": "I am still working.",
            "clean_response": "I am still working.",
            "turn_completed": False,
        }
    )

    plugin._route_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_result_is_queued_for_parent_while_parent_identity_is_offline():
    plugin = HubPlugin(event_bus=MagicMock())
    plugin._identity = AgentRuntime(
        name="worker",
        identity="worker-1",
        agent_id="worker-1-agent",
        parent_identity="koordinator",
    )
    plugin._presence = MagicMock()
    plugin._presence.discover_agents_async = AsyncMock(return_value=[])

    with patch(
        "plugins.hub.plugin.AgentMessenger.send_to_file", new=AsyncMock()
    ) as send_to_file:
        assert await plugin._report_detached_result("Result is ready.")

    message = send_to_file.await_args.args[1]
    assert send_to_file.await_args.args[0] == "koordinator"
    assert message.to == "koordinator"
    assert message.content.endswith("Result is ready.")
    assert message.metadata["_queued_for"] == ["koordinator"]
