"""Shared ChatGPT login command and Connect screen contract."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from kollabor.commands.system_commands.handlers.login import LoginCommandHandler
from kollabor.panels.connect import ConnectPanel
from plugins.altview.connect_altview import ConnectScreenState, connect_screen_lines
from plugins.hub.plugin import HubPlugin
from plugins.hub.relay_commands import ConnectSnapshot, JoinRequestRow


def test_default_enables_login_sync():
    assert HubPlugin.get_default_config()["plugins"]["hub"]["login_sync_enabled"] is True


def test_snapshot_preserves_login_status():
    snapshot = ConnectSnapshot(
        network="team", domain="example.com", trust="open", device="desk", relay_online=True, login="shared"
    )
    assert ConnectSnapshot.from_wire(snapshot.to_wire()).login == "shared"
    assert "chatgpt (shared)" in "\n".join(connect_screen_lines(ConnectScreenState(snapshot=snapshot), 120))


def test_join_request_offers_share():
    snapshot = ConnectSnapshot(
        network="team", domain="example.com", trust="open", device="desk", relay_online=True,
        requests=(JoinRequestRow("receipt", "server", "abcd"),),
    )
    assert "[s]hare login" in "\n".join(connect_screen_lines(ConnectScreenState(snapshot=snapshot), 120))


@pytest.mark.asyncio
async def test_panel_login_and_share_action():
    snapshot = ConnectSnapshot(
        network="team", domain="example.com", trust="open", device="desk", relay_online=True, login="local"
    ).to_wire()
    ctx = SimpleNamespace(hub_connect_snapshot=AsyncMock(return_value=snapshot))
    panel = await ConnectPanel().describe(ctx, {})
    assert {row["label"]: row["value"] for row in panel["summary"]}["Login"] == "chatgpt, this computer only"
    assert "share" in [action["id"] for action in panel["row_actions"]]


@pytest.mark.asyncio
async def test_logout_marks_login_off():
    storage = MagicMock()
    storage.logout = AsyncMock(return_value=True)
    bus = MagicMock()
    handler = LoginCommandHandler(MagicMock(), bus)
    with patch("kollabor_ai.oauth.OAuthTokenStorage", return_value=storage):
        result = await handler._logout()
    storage.logout.assert_awaited_once_with("openai")
    assert result.message == ("Logged out on this computer. The other devices keep the ChatGPT login; "
                              "to end it everywhere, log out of all devices at chatgpt.com.")
