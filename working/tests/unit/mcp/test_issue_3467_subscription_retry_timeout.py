"""A retry that never acknowledges cannot park recovery forever."""

import asyncio
from types import SimpleNamespace

import pytest

from kollabor_agent.mcp_change_notifier import MCPToolChangeNotifier


@pytest.mark.asyncio
async def test_hanging_subscription_retries_end_in_reported_loss():
    lost, blocked, reported = asyncio.Event(), asyncio.Event(), asyncio.Event()
    attempts = []

    class Subscription:
        honored = SimpleNamespace(tools_list_changed=True)

        def __aiter__(self):
            return self

        async def __anext__(self):
            await lost.wait()
            raise StopAsyncIteration

    class Context:
        async def __aenter__(self):
            attempts.append(1)
            if len(attempts) > 1:
                await blocked.wait()
            return Subscription()

        async def __aexit__(self, *_args):
            return None

    class Client:
        session = SimpleNamespace(protocol_version="2026-07-28", server_capabilities=SimpleNamespace(
            tools=SimpleNamespace(list_changed=True)
        ))

        def listen(self, **_kwargs):
            return Context()

    async def changed():
        return None

    async def paused():
        return True

    async def report():
        reported.set()

    async def immediate_retry(_delay):
        return None

    class InjectedDeadline:
        async def __aenter__(self):
            self.task = asyncio.current_task()
            asyncio.get_running_loop().call_soon(self.task.cancel)

        async def __aexit__(self, exc_type, _exc, _traceback):
            if exc_type is asyncio.CancelledError:
                self.task.uncancel()
                raise TimeoutError
            return False

    notifier = MCPToolChangeNotifier()
    notifier.set_tools_changed_handler(changed)
    notifier.set_tools_subscription_paused_handler(paused)
    notifier.set_tools_subscription_lost_handler(report)
    notifier._subscription_retry_wait = immediate_retry
    try:
        await notifier._start_tools_subscription(Client(), 10)
        notifier._subscription_timeout_factory = lambda _timeout: InjectedDeadline()
        lost.set()
        await asyncio.wait_for(reported.wait(), 10)
        assert len(attempts) == 4
        assert notifier.change_notifications_available is False
    finally:
        notifier._stop_tools_changed()
        blocked.set()
        if notifier._tools_subscription_task:
            await asyncio.gather(notifier._tools_subscription_task, return_exceptions=True)
