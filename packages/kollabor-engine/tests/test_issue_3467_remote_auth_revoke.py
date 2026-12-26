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
    app = create_app()
    assert app.state.mcp_remote_authorization is None
    broker = app.state.mcp_remote_authorization_pending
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


@pytest.mark.asyncio
async def test_phone_revocation_abandons_an_exchange_in_progress(monkeypatch, tmp_path):
    callback = "https://callback.example/mcp/return"
    attempt = "a" * 32
    entered = asyncio.Event()
    abandoned = asyncio.Event()

    async def complete(*_args):
        entered.set()
        await asyncio.Event().wait()

    async def abandon(server, attempt_id):
        assert (server, attempt_id) == ("fixture", attempt)
        abandoned.set()

    state = SimpleNamespace(
        begin_remote_mcp_authorization=AsyncMock(
            return_value={
                "status": "authorization_required",
                "attempt_id": attempt,
                "callback_uri": callback,
                "authorization_url": (
                    "https://issuer.example/authorize?state=fixture-state&"
                    "redirect_uri=https%3A%2F%2Fcallback.example%2Fmcp%2Freturn"
                ),
            }
        ),
        complete_remote_mcp_authorization=AsyncMock(side_effect=complete),
        abandon_mcp_authorization_start=AsyncMock(side_effect=abandon),
    )
    session = SimpleNamespace(state=state, _mcp_lock=asyncio.Lock())
    broker = RemoteMCPAuthorizationBroker(callback, {"agent": session}.get)
    link = phone_link.PhoneLink(
        SimpleNamespace(state=SimpleNamespace(mcp_remote_authorization=broker)), directory=tmp_path
    )
    link.start = AsyncMock()
    link._persist = MagicMock()
    link._event = MagicMock()
    link._invalidate = MagicMock()
    context = SessionReadContext(owner_id="local", phone_id="phone-one")
    link.records["phone-one"] = {"key": "a" * 64, "name": "Phone", "network": "fixture"}
    link._read_contexts["phone-one"] = context
    monkeypatch.setattr(phone_link, "get_daemon_pool", lambda: SimpleNamespace(close_streams_for_context=MagicMock()))
    task = None
    try:
        await broker.start("agent", "fixture", context)
        task = asyncio.create_task(
            broker.complete("agent", "fixture", attempt, context, "fixture-state", None, "code", None)
        )
        await asyncio.wait_for(entered.wait(), 30)
        await link.revoke("phone-one", close_client=False, return_status=False)
        await asyncio.wait_for(abandoned.wait(), 30)
        with pytest.raises((asyncio.CancelledError, ValueError)):
            await task
        assert context.revoked
        state.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", attempt)
    finally:
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await broker.close()
