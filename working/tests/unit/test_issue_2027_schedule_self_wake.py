"""A schedule fire for the coordinator's own agent starts a model turn (#2027).

Runs the real hub plugin from the relay bridge fixture (real receive path, a
model recorder that notes when a turn begins). The schedule timer sends its fire
through the router, addressed to the agent that owns the timer.
"""

# ruff: noqa: F811
from unittest.mock import AsyncMock

import pytest

from plugins.hub.models import HubMessage, MessageScope
from tests.unit.test_relay_agent_bridge import bridges  # noqa: F401


def _fire(hub, **metadata):
    return HubMessage(
        action="message",
        from_agent=hub._identity.agent_id,
        from_identity="schedule",
        to=hub._identity.identity,
        content="[schedule ab12cd34] Hello from the schedule",
        scope=MessageScope.DIRECT.value,
        metadata={"schedule_id": "ab12cd34", "manual_wake": True, **metadata},
    )


@pytest.mark.asyncio
async def test_a_schedule_fire_for_the_coordinators_own_agent_starts_a_turn(bridges):
    members, _wire = bridges
    (_bridge, hub, model, _bus), _other = members
    hub._presence.discover_agents_async = AsyncMock(return_value=[hub._identity])

    rejections = await hub._route_message(_fire(hub))

    assert rejections == []
    assert len(model.contexts) == 1, "no model turn began for the scheduled prompt"
    assert "Hello from the schedule" in model.conversation_history[-1].content
