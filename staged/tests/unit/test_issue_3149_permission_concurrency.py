"""Concurrent terminal and attached permission requests stay independent."""

import asyncio

import pytest

from kollabor.llm.permissions.attach_bridge import AttachPermissionBridge
from kollabor_events.permissions_models import ConfirmationResponse
from kollabor_tui.render_layout import LayoutManager


def details(name, option=None):
    result = {"tool_id": name, "permission_id": f"owner-{name}", "command": name}
    if option:
        result.update(source="acp", acp_options=[{"optionId": option, "kind": "allow_once"}])
    return result


@pytest.mark.parametrize("options", [(None, None), ("same", "same"), ("one", "two"), (None, "same")])
def test_overlapping_prompts_need_separate_answers(options):
    async def scenario():
        layout = LayoutManager(120, 30)
        first = asyncio.create_task(layout.show_permission_prompt(details("first", options[0])))
        second = asyncio.create_task(layout.show_permission_prompt(details("second", options[1])))
        await asyncio.sleep(0)
        assert layout.handle_permission_keypress("a")
        assert await asyncio.wait_for(first, 2) == (options[0] or ConfirmationResponse.APPROVE_ONCE)
        assert not second.done()
        await asyncio.sleep(0)
        assert layout.handle_permission_keypress("a")
        assert await asyncio.wait_for(second, 2) == (options[1] or ConfirmationResponse.APPROVE_ONCE)

    asyncio.run(scenario())


def test_cancelled_queued_prompt_and_stale_response_do_not_affect_next():
    async def scenario():
        layout = LayoutManager(120, 30)
        first = asyncio.create_task(layout.show_permission_prompt(details("first")))
        await asyncio.sleep(0)
        old_view = layout._permission_view
        queued = asyncio.create_task(layout.show_permission_prompt(details("queued")))
        next_prompt = asyncio.create_task(layout.show_permission_prompt(details("next")))
        await asyncio.sleep(0)
        queued.cancel()
        await asyncio.gather(queued, return_exceptions=True)
        assert layout.handle_permission_keypress("a")
        assert await asyncio.wait_for(first, 2) is ConfirmationResponse.APPROVE_ONCE
        await asyncio.sleep(0)
        old_view.handle_keypress("a")
        assert not next_prompt.done()
        assert layout.handle_permission_keypress("d")
        assert await asyncio.wait_for(next_prompt, 2) is ConfirmationResponse.DENY

    asyncio.run(scenario())


class Tap:
    def __init__(self):
        self.events = []

    def publish(self, event):
        self.events.append(event)


class Server:
    def register(self, method, handler):
        pass


def test_external_resolution_of_queued_request_preserves_active_prompt():
    async def scenario():
        bridge, layout, tap, server = AttachPermissionBridge(), LayoutManager(120, 30), Tap(), Server()
        native = asyncio.create_task(layout.show_permission_prompt(details("native")))
        await asyncio.sleep(0)
        acp_details = details("acp", "shared")
        acp = asyncio.create_task(bridge.request_confirmation(
            display_tap=tap, rpc_server=server, details=acp_details, timeout=None, local_layout_manager=layout
        ))
        await asyncio.sleep(0)
        assert bridge.try_settle_response("acp", "owner-acp", "shared")
        assert await asyncio.wait_for(acp, 2) == "shared"
        assert not native.done()
        assert layout.handle_permission_keypress("a")
        assert await asyncio.wait_for(native, 2) is ConfirmationResponse.APPROVE_ONCE

    asyncio.run(scenario())


def test_timeout_of_queued_request_preserves_active_prompt():
    async def scenario():
        bridge, layout, tap, server = AttachPermissionBridge(), LayoutManager(120, 30), Tap(), Server()
        native = asyncio.create_task(layout.show_permission_prompt(details("native")))
        await asyncio.sleep(0)
        acp = asyncio.create_task(bridge.request_confirmation(
            display_tap=tap, rpc_server=server, details=details("acp", "shared"), timeout=0, local_layout_manager=layout
        ))
        assert await asyncio.wait_for(acp, 2) is ConfirmationResponse.DENY
        assert not native.done()
        assert layout.handle_permission_keypress("a")
        assert await asyncio.wait_for(native, 2) is ConfirmationResponse.APPROVE_ONCE

    asyncio.run(scenario())
