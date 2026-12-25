"""Lost current-protocol subscriptions reconnect and refetch."""

import asyncio
from types import SimpleNamespace

import pytest

from kollabor_agent.mcp_change_notifier import MCPToolChangeNotifier


@pytest.mark.asyncio
async def test_lost_subscription_pauses_then_resubscribes_and_refreshes():
    lost, paused, refreshed, finish = (asyncio.Event() for _ in range(4))
    attempts = []

    class Subscription:
        honored = SimpleNamespace(tools_list_changed=True)

        def __init__(self, attempt):
            self.attempt = attempt

        def __aiter__(self):
            return self

        async def __anext__(self):
            if self.attempt == 1:
                await lost.wait()
                raise StopAsyncIteration
            await finish.wait()
            raise StopAsyncIteration

    class Context:
        async def __aenter__(self):
            attempts.append(len(attempts) + 1)
            return Subscription(len(attempts))

        async def __aexit__(self, *_args):
            return None

    class Client:
        session = SimpleNamespace(protocol_version="2026-07-28", server_capabilities=SimpleNamespace(
            tools=SimpleNamespace(list_changed=True)
        ))

        def listen(self, **_kwargs):
            return Context()

    notifier = MCPToolChangeNotifier()

    async def suspend():
        assert notifier.change_notifications_available is False
        paused.set()
        return True

    async def refresh():
        assert paused.is_set()
        refreshed.set()

    async def immediate_retry(_delay):
        return None

    notifier.set_tools_changed_handler(refresh)
    notifier.set_tools_subscription_paused_handler(suspend)
    notifier._subscription_retry_wait = immediate_retry
    try:
        await notifier._start_tools_subscription(Client(), 10)
        assert notifier.change_notifications_available is True
        lost.set()
        await asyncio.wait_for(refreshed.wait(), 10)
        assert attempts == [1, 2]
        assert notifier.change_notifications_available is True
    finally:
        notifier._stop_tools_changed()
        finish.set()
        if notifier._tools_subscription_task:
            await asyncio.gather(notifier._tools_subscription_task, return_exceptions=True)
