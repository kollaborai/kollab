"""A Let In Once guest ends when its conversation sends turn_end."""

from types import SimpleNamespace

import pytest

from tests.unit.test_issue_3071_contact_trust import AGENT, wire
from tests.unit.test_issue_3073_let_in_once import (
    _KNOCK,
    _SENDER,
    _act,
    _bridge,
    _disk,
    _ring,
)


@pytest.mark.asyncio
async def test_conversation_end_removes_guest_and_its_grant(tmp_path):
    plugin, bridge = _bridge(tmp_path)
    plugin.on_network_turn_end = lambda *_args: None
    bridge.directory.agents = lambda _workspace: [
        SimpleNamespace(agent_id="local-agent", name="operator", is_coordinator=False),
    ]
    _ring(bridge)
    await _act(bridge, "accept_once", {"id": _KNOCK, "agent": "operator"})
    payload = wire(
        bridge,
        _SENDER,
        9901,
        agent="operator",
        agent_id="local-agent",
        turn_end={"replies": 1, "failed": False},
    )
    await bridge._receive(_SENDER, "message", payload, _secure=True)
    await bridge._deliver_open_message(bridge.store.task(payload["id"]))

    assert _SENDER not in _disk(tmp_path).guests
    assert _SENDER not in _disk(tmp_path).approvals
    assert bridge.store.grants(bridge.commands.client.state.room) == []
    await bridge.close()
