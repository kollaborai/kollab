"""An immediately ended subscription cannot be reported as available."""

from types import SimpleNamespace

import pytest

from kollabor_agent.mcp_change_notifier import MCPToolChangeNotifier


@pytest.mark.asyncio
async def test_subscription_ending_before_start_returns_is_unavailable():
    class Subscription:
        honored = SimpleNamespace(tools_list_changed=True)

        def __aiter__(self):
            return self

        async def __anext__(self):
            raise StopAsyncIteration

    class Context:
        async def __aenter__(self):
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

    notifier = MCPToolChangeNotifier()
    notifier.set_tools_changed_handler(changed)
    await notifier._start_tools_subscription(Client(), 10)
    assert notifier.change_notifications_available is False
