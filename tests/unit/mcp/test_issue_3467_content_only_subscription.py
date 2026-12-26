"""Current servers can advertise content changes without tool changes."""

import asyncio
from types import SimpleNamespace

import pytest

from kollabor_agent.mcp_change_notifier import MCPToolChangeNotifier


@pytest.mark.asyncio
async def test_content_only_server_opens_its_advertised_subscription():
    done = asyncio.Event()
    requested = []

    class Subscription:
        honored = SimpleNamespace(tools_list_changed=False, resources_list_changed=True, prompts_list_changed=True)

        def __aiter__(self):
            return self

        async def __anext__(self):
            await done.wait()
            raise StopAsyncIteration

    class Context:
        async def __aenter__(self):
            return Subscription()

        async def __aexit__(self, *_args):
            return None

    class Client:
        session = SimpleNamespace(protocol_version="2026-07-28", server_capabilities=SimpleNamespace(
            tools=None, resources=SimpleNamespace(list_changed=True), prompts=SimpleNamespace(list_changed=True)
        ))

        def listen(self, **kwargs):
            requested.append(kwargs)
            return Context()

    async def changed():
        return None

    notifier = MCPToolChangeNotifier()
    notifier.set_tools_changed_handler(changed)
    try:
        await notifier._start_tools_subscription(Client(), 10)
        assert requested == [{
            "tools_list_changed": False,
            "resources_list_changed": True,
            "prompts_list_changed": True,
        }]
        assert notifier.change_notifications_available is True
    finally:
        notifier._stop_tools_changed()
        done.set()
        if notifier._tools_subscription_task:
            await asyncio.gather(notifier._tools_subscription_task, return_exceptions=True)
