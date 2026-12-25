"""Remote device settings do not expose saved MCP connection secrets."""

import json

import pytest
from fastapi import HTTPException
from kollabor_engine.device_settings_resources import call_device_resource
from kollabor_engine.routes import mcp

from kollabor_ai import profile_manager


@pytest.mark.asyncio
async def test_remote_device_reads_masked_settings_and_cannot_change_them(monkeypatch, tmp_path):
    secrets = {}
    monkeypatch.setattr(profile_manager, "_keyring_set", lambda key, value: secrets.__setitem__(key, value) or True)
    monkeypatch.setattr(profile_manager, "_keyring_get", secrets.get)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", tmp_path / "mcp_settings.json")
    await mcp.add_server(
        mcp.AddServerRequest(
            name="remote",
            type="http",
            url="https://example.com/mcp?key=fixture-query-secret",
            env={"API_KEY": "fixture-env-secret"},
        )
    )
    result = await call_device_resource(
        {"method": "GET", "resource": "/mcp/servers"},
        workspace=str(tmp_path),
        writable=False,
    )
    assert "fixture-query-secret" not in json.dumps(result)
    assert "fixture-env-secret" not in json.dumps(result)
    assert result["servers"]["remote"]["url"] == "https://example.com/mcp?••••••••"
    with pytest.raises(HTTPException) as exc:
        await call_device_resource(
            {"method": "POST", "resource": "/mcp/servers", "body": {}},
            workspace=str(tmp_path),
            writable=True,
        )
    assert exc.value.status_code == 403
