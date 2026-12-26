"""Legacy HTTP stream liveness cannot be assumed from subscribe alone."""

from types import SimpleNamespace

import pytest

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_legacy_http_subscription_does_not_claim_stream_liveness():
    class Client:
        session = SimpleNamespace(server_capabilities=SimpleNamespace(resources=SimpleNamespace(subscribe=True)))

        async def subscribe_resource(self, _uri):
            return None

    connection = MCPHttpConnection("one", "https://example.com/mcp")
    connection.protocol_version = "2025-11-25"
    await connection._subscribe_resource_changes(Client(), "docs://guide", 10)
    assert connection.resource_notifications_available is False
