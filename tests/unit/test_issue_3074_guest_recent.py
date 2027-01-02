"""Live one-hour guests appear in Recent while they are in."""

import time

import pytest

from tests.unit import test_relay_agent_bridge as bridge_tests
from tests.unit.test_issue_3074_recent_contact_messages import _wire

bridges = bridge_tests.bridges


@pytest.mark.asyncio
async def test_live_guest_message_is_in_recent(bridges):
    members, _ = bridges
    (left, _, _, _), (right, _, _, _) = members
    peer = left.commands.client.public_key
    payload = _wire(left, right, number=89)
    right.store.admit(
        right.commands.client.state.room, peer, payload, agent_name="sapphire", require_grant=False
    )
    state = right._state()
    state.state.guests[peer] = {"agent": "sapphire", "expires": int(time.time()) + 3600}
    state.state.peer_devices[peer] = "guest-phone"
    state.save()

    result = right._recent_contact_messages()

    assert result["recent"][0]["device"] == "guest-phone"
    assert result["recent"][0]["id"] == payload["id"]
