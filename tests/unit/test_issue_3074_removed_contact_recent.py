"""Recent rows remain visible after their contact is removed."""

import pytest

from tests.unit import test_relay_agent_bridge as bridge_tests
from tests.unit.test_issue_3074_recent_contact_messages import _wire

bridges = bridge_tests.bridges


@pytest.mark.asyncio
async def test_recent_row_stays_after_contact_removal(bridges):
    members, _ = bridges
    (left, _, _, _), (right, _, _, _) = members
    peer = left.commands.client.public_key
    device = right._peer_name(peer)
    right.set_peer_link(peer)
    right.store.grant(right.commands.client.state.room, peer, "sapphire")
    payload = _wire(left, right, number=88)
    await right._receive(peer, "message", payload, _secure=True)

    right.commands.client.revoke(peer)
    result = await right._rpc_knocks(
        {"agent_id": right.identity.agent_id, "action": "list", "args": {}}
    )

    (row,) = result["snapshot"]["recent"]
    assert (row["id"], row["device"]) == (payload["id"], device)
    # The name may go to another device; the key says whose message it was.
    assert row["key"] == peer
    assert await right._rpc_knocks(
        {"agent_id": right.identity.agent_id, "action": "message", "args": {"id": payload["id"]}}
    ) == {"message": {"id": payload["id"], "text": payload["content"]}}
