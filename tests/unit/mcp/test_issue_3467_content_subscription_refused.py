"""Content subscription failures must be visible without disabling tools."""

from types import SimpleNamespace

import pytest

from kollabor_agent.mcp_change_notifier import MCPToolChangeNotifier


@pytest.mark.asyncio
async def test_content_only_subscription_refusal_is_visible():
    class Context:
        async def __aenter__(self):
            raise RuntimeError("subscription unavailable")

        async def __aexit__(self, *_args):
            return None

    class Client:
        session = SimpleNamespace(
            protocol_version="2026-07-28",
            server_capabilities=SimpleNamespace(
                tools=None, resources=SimpleNamespace(list_changed=True), prompts=None
            ),
        )

        def listen(self, **_kwargs):
            return Context()

    async def changed():
        return None

    notifier = MCPToolChangeNotifier()
    notifier.set_tools_changed_handler(changed)
    await notifier._start_tools_subscription(Client(), 10)
    assert notifier.tool_notifications_required is False
    assert notifier.content_notifications_available is False
    assert notifier.change_notifications_available is False
