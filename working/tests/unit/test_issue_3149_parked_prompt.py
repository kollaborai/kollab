"""Parking a local prompt leaves its attached approval available."""

import asyncio

from kollabor.llm.permissions.attach_bridge import AttachPermissionBridge
from kollabor_events.permissions_models import ConfirmationResponse
from kollabor_tui.render_layout import LayoutManager


class Tap:
    def publish(self, event):
        pass


class Server:
    def register(self, method, handler):
        pass


def test_parking_closes_local_prompt_without_settling_card():
    async def scenario():
        bridge = AttachPermissionBridge()
        layout = LayoutManager(120, 30)
        task = asyncio.create_task(bridge.request_confirmation(
            display_tap=Tap(), rpc_server=Server(), timeout=None, local_layout_manager=layout,
            details={"tool_id": "one", "permission_id": "owner", "command": "one"},
        ))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        bridge.park("one", "owner")
        layout.cancel_permission_prompt(tool_id="one", permission_id="owner")
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert not task.done()
        assert bridge.try_settle_response("one", "owner", ConfirmationResponse.APPROVE_ONCE)
        assert await asyncio.wait_for(task, 1) is ConfirmationResponse.APPROVE_ONCE

    asyncio.run(scenario())
