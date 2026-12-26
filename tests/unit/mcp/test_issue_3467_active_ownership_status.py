"""A storage replacement during MCP sign-in must remain identifiable."""

import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx2
import pytest

import kollabor_agent.mcp_integration as integration_module
import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="Open-directory replacement needs a Windows-specific fixture")
async def test_http_connection_reports_storage_replacement_during_authentication(tmp_path, monkeypatch):
    oauth = tmp_path / "oauth"
    oauth.mkdir(mode=0o700)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: oauth)
    store = storage_module.MCPTokenStorage("fixture", "https://fixture.invalid/mcp")

    class StorageAuth(httpx2.Auth):
        async def async_auth_flow(self, request):
            await store._get(f"{store._prefix}-active")
            yield request

    async with store.lease():
        oauth.rename(tmp_path / "original-oauth")
        oauth.mkdir(mode=0o700)
        connection = MCPHttpConnection(
            "fixture", "https://fixture.invalid/mcp", auth=StorageAuth(),
            http_transport=httpx2.MockTransport(lambda _request: httpx2.Response(500)),
        )
        try:
            assert not await connection.connect()
            assert connection.error_kind == "connection_guard_changed"
        finally:
            await connection.close()


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="Open-directory replacement needs a Windows-specific fixture")
async def test_local_signin_status_explains_replacement_after_challenge(tmp_path, monkeypatch):
    oauth = tmp_path / "oauth"
    oauth.mkdir(mode=0o700)
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: oauth)
    monkeypatch.setattr(integration_module, "get_config_directory", lambda: tmp_path)
    monkeypatch.setattr(integration_module.MCPIntegration, "_load_mcp_config", lambda _self: None)
    store = storage_module.MCPTokenStorage("fixture", "https://fixture.invalid/mcp")
    proceed = asyncio.Event()
    challenged = asyncio.Event()

    class StorageAuth(httpx2.Auth):
        async def async_auth_flow(self, request):
            challenged.set()
            await proceed.wait()
            await store._get(f"{store._prefix}-active")
            yield request

    class Authorization:
        def __init__(self, *_args, **_kwargs):
            self.provider = StorageAuth()

        async def challenge(self):
            await challenged.wait()
            return "https://issuer.invalid/authorize?state=fixture"

        def validate_response_issuer(self, _issuer):
            return None

        def cancel(self):
            pass

    receiver = SimpleNamespace(
        start=AsyncMock(return_value="http://127.0.0.1:1234/callback"), close=AsyncMock(),
        expect_state=lambda _state: None, expect_issuer=lambda _validator: None,
    )
    monkeypatch.setattr(integration_module, "MCPLoopbackCallback", lambda _callback: receiver)
    monkeypatch.setattr(integration_module, "MCPAuthorization", Authorization)
    monkeypatch.setattr(integration_module, "MCPHttpConnection", lambda *args, **kwargs: MCPHttpConnection(
        *args, http_transport=httpx2.MockTransport(lambda _request: httpx2.Response(500)), **kwargs,
    ))
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": "https://fixture.invalid/mcp"}
    try:
        result = await integration.begin_local_mcp_authorization("fixture")
        attempt = result["attempt_id"]
        task = integration._oauth_attempts[attempt][2]
        oauth.rename(tmp_path / "original-oauth")
        oauth.mkdir(mode=0o700)
        proceed.set()
        await asyncio.gather(task, return_exceptions=True)
        assert integration.mcp_authorization_status("fixture", attempt) == "connection_guard_changed"
        assert integration.server_errors["fixture"] == "connection_guard_changed"
        assert "Stop all Kollab processes" in integration.start_errors["fixture"]
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
async def test_unrelated_authentication_errors_do_not_claim_storage_changed():
    class FailingAuth(httpx2.Auth):
        async def async_auth_flow(self, request):
            raise ValueError("private fixture detail")
            yield request

    connection = MCPHttpConnection(
        "fixture", "https://fixture.invalid/mcp", auth=FailingAuth(),
        http_transport=httpx2.MockTransport(lambda _request: httpx2.Response(500)),
    )
    try:
        assert not await connection.connect()
        assert connection.error_kind != "connection_guard_changed"
    finally:
        await connection.close()
