"""A schedule fire aimed at the coordinator's own agent must reach it (#2027).

The schedule timer runs inside the coordinator, so a fire for the coordinator's
own agent is a message to the sending process. `_route_message` skips the
sender's own agent id, queues nothing for it and records no rejection, so the
fire was logged as delivered and no turn ever ran.
"""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.append(str(Path(__file__).parent.parent.parent))

from kollabor_agent.runtime import AgentRuntime
from plugins.hub.models import HubMessage, MessageScope
from plugins.hub.plugin import HubPlugin


def _plugin(receive_result=True):
    me = AgentRuntime(
        identity="koordinator",
        agent_id="agent-1",
        state="ready",
        socket_path="/tmp/koordinator-2027.sock",
    )
    plugin = object.__new__(HubPlugin)
    plugin._identity = me
    plugin._relay_agent = None
    plugin._vault = None
    plugin._presence = SimpleNamespace(discover_agents_async=_discover([me]))
    plugin._trace_delivery = lambda *args, **kwargs: None
    plugin._decide_sender_delivery = lambda message: SimpleNamespace(
        mode="allow", trace_level="info", reason=""
    )
    plugin.received = []

    async def receive(message):
        plugin.received.append(message)
        return receive_result

    plugin._on_message_received = receive
    return plugin


def _discover(agents):
    async def discover():
        return agents

    return discover


def _message(**metadata):
    return HubMessage(
        action="message",
        from_agent="agent-1",
        from_identity="schedule",
        to="koordinator",
        content="[schedule ab12cd34] Hello",
        scope=MessageScope.DIRECT.value,
        metadata=metadata,
    )


def test_a_schedule_fire_for_the_coordinators_own_agent_reaches_it():
    plugin = _plugin()
    message = _message(schedule_id="ab12cd34", manual_wake=True)
    rejections = asyncio.run(plugin._route_message(message))
    assert rejections == []
    assert [m.content for m in plugin.received] == ["[schedule ab12cd34] Hello"]


def test_an_agent_that_refuses_the_fire_is_reported_not_delivered():
    plugin = _plugin(receive_result=False)
    message = _message(schedule_id="ab12cd34", manual_wake=True)
    rejections = asyncio.run(plugin._route_message(message))
    assert [who for who, _why in rejections] == ["koordinator"]


def test_an_ordinary_message_to_oneself_is_still_not_looped_back():
    plugin = _plugin()
    rejections = asyncio.run(plugin._route_message(_message()))
    assert rejections == []
    assert plugin.received == []
