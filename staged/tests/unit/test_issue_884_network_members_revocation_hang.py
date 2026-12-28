"""Keep the in-process membership sync path on the relay transport."""

import pytest

from .test_network_members import close_net, make_net


@pytest.mark.asyncio
async def test_membership_sync_uses_the_relay_client_transport(tmp_path):
    wire, nodes = await make_net(tmp_path, "mac", "srv-b")
    try:
        assert all(
            node.bridge.membership_sync._transport is node.client for node in nodes
        )
    finally:
        await close_net(wire, nodes)
