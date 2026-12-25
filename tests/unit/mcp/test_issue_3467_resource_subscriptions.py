"""Resource reads can follow updates on both current and older MCP transports."""

import asyncio
from types import SimpleNamespace

import pytest
from mcp.client.subscriptions import ResourceUpdated
from mcp.types import ResourceUpdatedNotification, ResourceUpdatedNotificationParams

from kollabor_agent.mcp_change_notifier import MCPToolChangeNotifier


@pytest.mark.asyncio
async def test_current_resource_updates_invalidate_content_once_subscribed():
    trigger, emitted, delivered, end = asyncio.Event(), asyncio.Event(), asyncio.Event(), asyncio.Event()
    requested = []

    class Subscription:
        honored = SimpleNamespace(resource_subscriptions=["docs://guide"])

        def __aiter__(self):
            return self

        async def __anext__(self):
            await trigger.wait()
            if emitted.is_set():
                await end.wait()
                raise StopAsyncIteration
            emitted.set()
            return ResourceUpdated(uri="docs://guide")

    class Context:
        async def __aenter__(self):
            return Subscription()

        async def __aexit__(self, *_args):
            return None

    class Client:
        session = SimpleNamespace(server_capabilities=SimpleNamespace(resources=SimpleNamespace(subscribe=True)))

        def listen(self, **kwargs):
            requested.append(kwargs)
            return Context()

    notifier = MCPToolChangeNotifier()
    notifier.protocol_version = "2026-07-28"
    invalidate = notifier._invalidate_content

    def observe_invalidation():
        invalidate()
        delivered.set()

    notifier._invalidate_content = observe_invalidation
    try:
        await notifier._subscribe_resource_changes(Client(), "docs://guide", 10)
        before = notifier.content_revision
        await notifier._subscribe_resource_changes(Client(), "docs://guide", 10)
        assert len(requested) == 1
        trigger.set()
        await asyncio.wait_for(delivered.wait(), 30)
        assert notifier.content_revision != before
    finally:
        end.set()
        await notifier._close_resource_subscriptions()


@pytest.mark.asyncio
async def test_older_resource_notification_invalidates_subscribed_content():
    class Client:
        session = SimpleNamespace(server_capabilities=SimpleNamespace(resources=SimpleNamespace(subscribe=True)))

        def __init__(self):
            self.uris = []

        async def subscribe_resource(self, uri):
            self.uris.append(uri)

    client = Client()
    notifier = MCPToolChangeNotifier()
    notifier.protocol_version = "2025-06-18"
    try:
        await notifier._subscribe_resource_changes(client, "docs://guide", 10)
        await notifier._subscribe_resource_changes(client, "docs://guide", 10)
        assert client.uris == ["docs://guide"]
        before = notifier.content_revision
        await notifier._mcp_message_handler(ResourceUpdatedNotification(
            params=ResourceUpdatedNotificationParams(uri="docs://guide")
        ))
        assert notifier.content_revision != before
    finally:
        await notifier._close_resource_subscriptions()
