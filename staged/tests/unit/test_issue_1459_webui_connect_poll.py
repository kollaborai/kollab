"""The browser join poll keeps recovery copy inside the page."""

from types import SimpleNamespace

import pytest

from kollabor.panels.connect import ConnectJoinPanel


@pytest.mark.asyncio
async def test_webui_join_poll_failure_does_not_send_user_to_terminal():
    async def unavailable(_receipt):
        raise OSError("relay unavailable")

    context = SimpleNamespace(hub_enroll_status=unavailable)
    result = await ConnectJoinPanel()._status(
        context,
        {
            "receipt_id": "r" * 32,
            "domain": "example.test",
            "_kollab_input_source": "webui",
        },
    )

    assert result["ok"] is True
    assert result["poll"]
    assert "/connect status" not in result["message"]
