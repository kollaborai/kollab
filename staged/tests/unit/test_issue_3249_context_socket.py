"""Context ledger broadcasts use the same local socket path as Hub messages."""

import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from plugins.hub import messenger
from plugins.hub.messenger import AgentSocketServer
from plugins.hub.models import HubMessage
from plugins.hub.plugin import HubPlugin


@pytest.fixture
def socket_dir():
    with tempfile.TemporaryDirectory(prefix="k3249-") as directory:
        yield Path(directory)


@pytest.mark.asyncio
async def test_context_update_reaches_bridge_without_mailbox(tmp_path, monkeypatch, socket_dir):
    monkeypatch.setattr(messenger, "get_socket_dir", lambda: socket_dir)
    monkeypatch.setattr(messenger, "get_messages_dir", lambda: tmp_path / "mail")
    bridge = MagicMock()
    receiver = HubPlugin(event_bus=MagicMock())
    receiver._acp_tools = MagicMock()
    receiver._acp_tools.return_value.consume.return_value = False
    receiver._get_context_service = MagicMock()
    receiver._get_context_service.return_value.get_hub_bridge.return_value = bridge
    server = AgentSocketServer("receiver", receiver._on_message_received)
    socket = await server.start()
    sender = HubPlugin(event_bus=MagicMock())
    sender._resolve_dial_target = MagicMock(return_value=(socket, None))
    sender._trace_delivery = MagicMock()
    agent = MagicMock(identity="receiver", socket_path=socket)
    message = HubMessage(
        action="context_ledger_update",
        from_identity="sender",
        metadata={"type": "context_ledger_update", "entry": {"file_path": "résumé.py"}},
    )
    try:
        assert await sender._deliver_to_agent(agent, message)
        sender._trace_delivery.assert_called_once_with(
            message, "socket_send_succeeded", target="receiver", detail=socket
        )
        bridge.on_peer_broadcast.assert_called_once_with(message.metadata)
        assert not list((tmp_path / "mail").rglob("*.json"))
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_refused_socket_update_still_falls_back_to_mailbox(tmp_path, monkeypatch):
    monkeypatch.setattr(messenger, "get_messages_dir", lambda: tmp_path)
    monkeypatch.setattr(messenger.AgentMessenger, "send_to_agent", AsyncMock(return_value=False))
    sender = HubPlugin(event_bus=MagicMock())
    sender._resolve_dial_target = MagicMock(return_value=("older-peer", None))
    sender._trace_delivery = MagicMock()
    agent = MagicMock(identity="receiver", socket_path="older-peer")
    message = HubMessage(action="context_ledger_update", from_identity="sender")

    assert await sender._deliver_to_agent(agent, message)
    assert len(list((tmp_path / "receiver").glob("*.json"))) == 1
    sender._trace_delivery.assert_called_once_with(
        message, "socket_send_failed", target="receiver", detail="older-peer"
    )
