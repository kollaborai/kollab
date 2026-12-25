"""Client metadata settings survive edits and reject unsafe identifiers."""

import json

import pytest
from fastapi import HTTPException
from kollabor_engine.routes import mcp


@pytest.fixture
def settings(monkeypatch, tmp_path):
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", tmp_path / "mcp_settings.json")
    return tmp_path / "mcp_settings.json"


@pytest.mark.asyncio
async def test_metadata_url_round_trips_and_unrelated_edits_preserve_it(settings):
    metadata = "https://client.example/client.json?version=public"
    await mcp.add_server(mcp.AddServerRequest(name="remote", type="http", url="https://resource.example/mcp",
                                               client_metadata_url=metadata))
    assert (await mcp.list_servers())["servers"]["remote"]["client_metadata_url"] == metadata
    await mcp.update_server("remote", mcp.UpdateServerRequest(type="http", url="https://resource.example/mcp",
                                                               description="updated"))
    assert json.loads(settings.read_text())["servers"]["remote"]["client_metadata_url"] == metadata
    await mcp.update_server("remote", mcp.UpdateServerRequest(type="http", url="https://resource.example/mcp",
                                                               client_metadata_url=None))
    assert "client_metadata_url" not in json.loads(settings.read_text())["servers"]["remote"]


@pytest.mark.asyncio
async def test_invalid_metadata_url_is_rejected_without_echoing_secret(settings):
    body = mcp.AddServerRequest(name="remote", type="http", url="https://resource.example/mcp",
                                client_metadata_url="https://user:fixture-secret@client.example/client.json")
    with pytest.raises(HTTPException) as error:
        await mcp.add_server(body)
    assert error.value.status_code == 400
    assert "fixture-secret" not in str(error.value.detail)
    assert not settings.exists()
