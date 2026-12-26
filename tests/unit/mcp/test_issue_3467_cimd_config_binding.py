"""Changing a client metadata identifier cannot reuse another client's token."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent import mcp_integration
from kollabor_agent.mcp_oauth import MCPAuthorization


@pytest.mark.asyncio
async def test_client_metadata_change_isolates_old_records_without_deleting_them(monkeypatch, tmp_path):
    vault = {}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    endpoint = "https://resource.example/mcp"
    issuer = "https://issuer.example"
    original = storage_module.MCPTokenStorage("server", endpoint)
    async with original.lease():
        await original.set_client_info(OAuthClientInformationFull(client_id="dynamic", issuer=issuer))
        await original.set_tokens(OAuthToken(access_token="old-token"))
    url = "https://client.example/metadata.json?version=public"
    changed = storage_module.MCPTokenStorage("server", endpoint, client_metadata_url=url)
    async with changed.lease():
        assert await changed.get_client_info() is None
        assert await changed.get_tokens() is None
        await changed.set_client_info(OAuthClientInformationFull(client_id=url, issuer=issuer))
        await changed.set_tokens(OAuthToken(access_token="new-token"))
    restarted = storage_module.MCPTokenStorage("server", endpoint, client_metadata_url=url)
    async with restarted.lease():
        assert (await restarted.get_tokens()).access_token == "new-token"
        assert (await restarted.get_client_info()).client_id == url
        keys = await restarted.credential_keys()
    async with original.lease():
        assert await original.get_tokens() is None
        assert await original.get_client_info() is None
    other = storage_module.MCPTokenStorage("server", endpoint, client_metadata_url="https://other.example/client.json")
    async with other.lease():
        assert await other.get_tokens() is None
    assert any("old-token" in value for value in vault.values())
    assert all(key in keys for key, value in vault.items() if "old-token" in value or "new-token" in value)


@pytest.mark.asyncio
async def test_authorization_rejects_storage_for_another_client_id(monkeypatch, tmp_path):
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp")
    with pytest.raises(ValueError, match="storage"):
        MCPAuthorization(
            "https://resource.example/mcp",
            "http://127.0.0.1:12345/callback",
            store,
            client_metadata_url="https://client.example/client.json",
        )


@pytest.mark.asyncio
async def test_agent_authorization_uses_the_configured_metadata_identity(monkeypatch, tmp_path):
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    captured = []
    metadata_url = "https://client.example/client.json"

    class Authorization:
        def __init__(self, _url, _redirect, storage, **options):
            captured.append((storage.client_metadata_url, options.get("client_metadata_url")))
            self.provider = object()

        async def challenge(self):
            await asyncio.Event().wait()

        def cancel(self):
            pass

    class Connection:
        def __init__(self, *_args, **_kwargs):
            self.initialized = True
            self.close = AsyncMock()

    monkeypatch.setattr(mcp_integration, "MCPAuthorization", Authorization)
    monkeypatch.setattr(mcp_integration, "MCPHttpConnection", Connection)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["server"] = {
        "type": "http",
        "url": "https://resource.example/mcp",
        "client_metadata_url": metadata_url,
    }
    integration._finish_authorized_server = AsyncMock()

    async def connect(server, _url, connection_override=None):
        integration.server_connections[server] = connection_override
        integration._active_connections.add(connection_override)
        return []

    integration._connect_and_list_tools = connect
    try:
        result = await integration.begin_mcp_authorization("server", "http://127.0.0.1:12345/callback")
        assert result["status"] == "connected"
        assert captured == [(metadata_url, metadata_url)]
    finally:
        await integration.shutdown()
