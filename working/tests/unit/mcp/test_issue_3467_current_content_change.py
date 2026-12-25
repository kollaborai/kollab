"""Current content notifications invalidate the visible server revision."""

import asyncio
from types import SimpleNamespace

import pytest
from mcp.client.subscriptions import PromptsListChanged, ResourcesListChanged

from kollabor_agent.mcp_change_notifier import MCPToolChangeNotifier


@pytest.mark.asyncio
@pytest.mark.parametrize("event", [ResourcesListChanged(), PromptsListChanged()])
async def test_current_content_subscription_advances_revision(event):
    trigger, consumed, done = asyncio.Event(), asyncio.Event(), asyncio.Event()

    class Subscription:
        honored = SimpleNamespace(tools_list_changed=True, resources_list_changed=True, prompts_list_changed=True)
        sent = False

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self.sent:
                await trigger.wait()
                self.sent = True
                return event
            consumed.set()
            await done.wait()
            raise StopAsyncIteration

    class Context:
        async def __aenter__(self):
            return Subscription()

        async def __aexit__(self, *_args):
            return None

    class Client:
        session = SimpleNamespace(protocol_version="2026-07-28", server_capabilities=SimpleNamespace(
            tools=SimpleNamespace(list_changed=True), resources=SimpleNamespace(list_changed=True),
            prompts=SimpleNamespace(list_changed=True)
        ))

        def listen(self, **_kwargs):
            return Context()

    async def changed():
        return None

    notifier = MCPToolChangeNotifier()
    notifier.set_tools_changed_handler(changed)
    try:
        await notifier._start_tools_subscription(Client(), 10)
        before = notifier.content_revision
        trigger.set()
        await asyncio.wait_for(consumed.wait(), 10)
        assert notifier.content_revision != before
    finally:
        notifier._stop_tools_changed()
        done.set()
        if notifier._tools_subscription_task:
            await asyncio.gather(notifier._tools_subscription_task, return_exceptions=True)
