"""A native prompt and the ACP permission bridge share one terminal safely."""

import asyncio

from kollabor.llm.acp_bridge import ACPPermissionBridge, ACPPermissionRequest
from kollabor_events.permissions_models import ConfirmationResponse
from kollabor_tui.render_layout import LayoutManager


def test_native_and_acp_bridge_overlap():
    async def scenario():
        layout = LayoutManager(120, 30)
        started = asyncio.Event()

        async def decide(request):
            started.set()
            return await layout.show_permission_prompt({
                "tool_id": request.request_id,
                "source": "acp",
                "acp_options": list(request.options),
            })

        bridge = ACPPermissionBridge(decide)
        bridge.bind("session", 1)
        request = ACPPermissionRequest(
            request_id="acp", session_id="session", generation=1, operation=None,
            workspace=".", profile="test", options=({"optionId": "allow-once", "kind": "allow_once"},),
        )
        native = asyncio.create_task(layout.show_permission_prompt({"tool_id": "native", "command": "native"}))
        await asyncio.sleep(0)
        acp = asyncio.create_task(bridge.request(request))
        await started.wait()
        assert layout.handle_permission_keypress("a")
        assert await asyncio.wait_for(native, 2) is ConfirmationResponse.APPROVE_ONCE
        assert not acp.done()
        await asyncio.sleep(0)
        assert layout.handle_permission_keypress("a")
        assert await asyncio.wait_for(acp, 2) == "allow-once"

    asyncio.run(scenario())
