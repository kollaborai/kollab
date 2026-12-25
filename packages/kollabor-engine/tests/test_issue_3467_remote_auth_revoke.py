"""Remote authorization is configured locally and follows PhoneLink revocation."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from kollabor_engine import phone_link
from kollabor_engine.mcp_remote_authorization import RemoteMCPAuthorizationBroker
from kollabor_engine.server import create_app
from kollabor_engine.session_context import SessionReadContext


@pytest.mark.asyncio
async def test_engine_enables_broker_only_for_valid_local_configuration(monkeypatch):
    monkeypatch.delenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", raising=False)
    monkeypatch.delenv("KOLLAB_MCP_REMOTE_AUTH_EXPERIMENTAL", raising=False)
    assert getattr(create_app().state, "mcp_remote_authorization", None) is None
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", "https://callback.example/mcp/return")
    assert getattr(create_app().state, "mcp_remote_authorization", None) is None
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_AUTH_EXPERIMENTAL", "1")
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", "http://insecure.example/return")
    assert getattr(create_app().state, "mcp_remote_authorization", None) is None
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", "https://callback.example/mcp/return")
    broker = create_app().state.mcp_remote_authorization
    assert isinstance(broker, RemoteMCPAuthorizationBroker)
    await broker.close()


@pytest.mark.asyncio
async def test_phone_revocation_notifies_broker_with_server_owned_context(monkeypatch, tmp_path):
    called = asyncio.Event()

    async def revoke_context(context):
        assert context.revoked
        called.set()

    broker = SimpleNamespace(revoke_context=AsyncMock(side_effect=revoke_context))
    app = SimpleNamespace(state=SimpleNamespace(mcp_remote_authorization=broker))
    link = phone_link.PhoneLink(app, directory=tmp_path)
    link.start = AsyncMock()
    link._persist = MagicMock()
    link._event = MagicMock()
    link._invalidate = MagicMock()
    identifier = "phone-one"
    context = SessionReadContext(owner_id="local", phone_id=identifier)
    link.records[identifier] = {"key": "a" * 64, "name": "Phone", "network": "fixture"}
    link._read_contexts[identifier] = context
    monkeypatch.setattr(phone_link, "get_daemon_pool", lambda: SimpleNamespace(close_streams_for_context=MagicMock()))
    assert await link.revoke(identifier, close_client=False, return_status=False) == {"revoked": True}
    tick = asyncio.Event()
    asyncio.get_running_loop().call_soon(tick.set)
    await tick.wait()
    assert called.is_set()
    broker.revoke_context.assert_awaited_once_with(context)
