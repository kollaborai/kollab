"""Resource monitoring fails visibly and recovers without closing tools."""

import asyncio
from types import SimpleNamespace

import pytest

from kollabor_agent.mcp_change_notifier import MCPToolChangeNotifier


@pytest.mark.asyncio
async def test_dropped_resource_subscription_marks_stale_then_recovers():
    drop, retry_allowed, lost, recovered, end = (asyncio.Event() for _ in range(5))
    opened = 0

    class Subscription:
        honored = SimpleNamespace(resource_subscriptions=["docs://guide"])

        def __init__(self, first):
            self.first = first

        def __aiter__(self):
            return self

        async def __anext__(self):
            if self.first:
                await drop.wait()
                raise RuntimeError("stream ended")
            await end.wait()
            raise StopAsyncIteration

    class Context:
        async def __aenter__(self):
            nonlocal opened
            opened += 1
            return Subscription(opened == 1)

        async def __aexit__(self, *_args):
            return None

    class Client:
        session = SimpleNamespace(server_capabilities=SimpleNamespace(resources=SimpleNamespace(subscribe=True)))

        def listen(self, **_kwargs):
            return Context()

    notifier = MCPToolChangeNotifier()
    notifier.protocol_version = "2026-07-28"
    original = notifier._invalidate_content
    invalidations = 0

    def observe():
        nonlocal invalidations
        original()
        invalidations += 1
        (lost if invalidations == 1 else recovered).set()

    async def retry(_delay):
        await retry_allowed.wait()

    notifier._invalidate_content = observe
    notifier._subscription_retry_wait = retry
    try:
        await notifier._subscribe_resource_changes(Client(), "docs://guide", 10)
        assert notifier.resource_notifications_available is True
        drop.set()
        await asyncio.wait_for(lost.wait(), 30)
        assert notifier.resource_notifications_available is False
        retry_allowed.set()
        await asyncio.wait_for(recovered.wait(), 30)
        assert notifier.resource_notifications_available is True
        assert opened == 2
    finally:
        end.set()
        await notifier._close_resource_subscriptions()


@pytest.mark.asyncio
async def test_missing_subscribe_capability_is_reported():
    client = SimpleNamespace(session=SimpleNamespace(server_capabilities=SimpleNamespace(resources=SimpleNamespace(
        subscribe=False
    ))))
    notifier = MCPToolChangeNotifier()
    notifier.protocol_version = "2026-07-28"
    await notifier._subscribe_resource_changes(client, "docs://guide", 10)
    assert notifier.resource_notifications_available is False
