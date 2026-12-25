"""The protected query reaches the configured HTTP server after reload."""

import json

import httpx2
import pytest

from kollabor_agent.mcp_http import MCPHttpConnection
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.mcp_manager import MCPManager
from kollabor_ai import profile_manager


@pytest.mark.asyncio
async def test_saved_query_reaches_http_transport(monkeypatch, tmp_path, caplog):
    secrets = {}
    monkeypatch.setattr(profile_manager, "_keyring_set", lambda key, value: secrets.__setitem__(key, value) or True)
    monkeypatch.setattr(profile_manager, "_keyring_get", secrets.get)
    manager = MCPManager(mcp_dir=tmp_path)
    url = "https://example.com/mcp?key=transport-fixture-secret"
    manager.upsert_server("remote", {"type": "http", "url": url})
    integration = MCPIntegration.__new__(MCPIntegration)
    integration.mcp_servers = {}
    integration._load_config_from_dir(tmp_path, "global")
    seen = []

    async def respond(request):
        seen.append(str(request.url))
        body = json.loads(await request.aread())
        assert body["method"] == "server/discover"
        result = {"supportedVersions": ["2026-07-28"], "capabilities": {}}
        return httpx2.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    connection = MCPHttpConnection("remote", integration.mcp_servers["remote"]["url"],
                                   http_transport=httpx2.MockTransport(respond))
    try:
        assert await connection.connect()
        assert seen == [url]
        assert "transport-fixture-secret" not in caplog.text
    finally:
        await connection.close()
