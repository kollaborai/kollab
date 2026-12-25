"""Resource monitoring is bounded and failed subscriptions stay visible."""

from types import SimpleNamespace

import pytest

from kollabor_agent.mcp_change_notifier import MCPToolChangeNotifier


@pytest.mark.asyncio
async def test_resource_monitoring_is_bounded_per_connection():
    class Client:
        session = SimpleNamespace(server_capabilities=SimpleNamespace(resources=SimpleNamespace(subscribe=True)))

        def __init__(self):
            self.uris = []

        async def subscribe_resource(self, uri):
            self.uris.append(uri)

    client = Client()
    notifier = MCPToolChangeNotifier()
    notifier.protocol_version = "2025-06-18"
    for index in range(65):
        await notifier._subscribe_resource_changes(client, f"docs://{index}", 10)
    assert len(client.uris) == 64
    assert notifier.resource_notifications_available is False
    await notifier._close_resource_subscriptions()


@pytest.mark.asyncio
async def test_refused_current_resource_subscription_reports_unavailable():
    class Context:
        async def __aenter__(self):
            return SimpleNamespace(honored=SimpleNamespace(resource_subscriptions=[]))

        async def __aexit__(self, *_args):
            return None

    class Client:
        session = SimpleNamespace(server_capabilities=SimpleNamespace(resources=SimpleNamespace(subscribe=True)))

        def listen(self, **_kwargs):
            return Context()

    notifier = MCPToolChangeNotifier()
    notifier.protocol_version = "2026-07-28"
    try:
        await notifier._subscribe_resource_changes(Client(), "docs://guide", 10)
        assert notifier.resource_notifications_available is False
    finally:
        await notifier._close_resource_subscriptions()
