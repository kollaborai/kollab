"""Queued cancellation must not wait for or affect a different request."""

import asyncio

from kollabor_events.permissions_models import ConfirmationResponse
from kollabor_tui.render_layout import LayoutManager


def test_cancel_owner_while_queued():
    async def scenario():
        layout = LayoutManager(120, 30)
        first = asyncio.create_task(layout.show_permission_prompt({"request_id": "first", "command": "one"}))
        queued = asyncio.create_task(layout.show_permission_prompt({"request_id": "second", "command": "two"}))
        await asyncio.sleep(0)
        layout.cancel_permission_prompt(request_id="second")
        assert await asyncio.wait_for(queued, 1) is ConfirmationResponse.CANCEL
        assert not first.done()
        assert layout.handle_permission_keypress("a")
        assert await asyncio.wait_for(first, 1) is ConfirmationResponse.APPROVE_ONCE

    asyncio.run(scenario())
