"""HTTP query secrets must not be written to MCP settings."""

import json

import pytest
from fastapi import HTTPException
from kollabor_engine.routes import mcp

from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.mcp_manager import MCPManager
from kollabor_ai import profile_manager


@pytest.fixture
def secret_store(monkeypatch):
    values = {}
    monkeypatch.setattr(profile_manager, "_keyring_set", lambda key, value: values.__setitem__(key, value) or True)
    monkeypatch.setattr(profile_manager, "_keyring_get", values.get)
    return values


def test_manager_protects_query_and_runtime_restores_it(tmp_path, secret_store):
    manager = MCPManager(mcp_dir=tmp_path)
    original = "https://example.com/mcp?token=private-fixture&mode=read"
    shown = manager.upsert_server("remote", {"type": "http", "url": original})
    assert "private-fixture" not in manager.config_path.read_text()
    assert "private-fixture" not in json.dumps(shown)
    assert shown["url"] == "https://example.com/mcp?••••••••"
    manager.upsert_server("remote", {**shown, "description": "edited"})
    integration = MCPIntegration.__new__(MCPIntegration)
    integration.mcp_servers = {}
    integration._load_config_from_dir(tmp_path, "local")
    assert integration.mcp_servers["remote"]["url"] == original
    with pytest.raises(ValueError, match="Re-enter the query"):
        manager.upsert_server("remote", {**shown, "url": "https://other.example/mcp?••••••••"})
    assert "private-fixture" not in manager.config_path.read_text()


@pytest.mark.asyncio
async def test_engine_protects_query_and_preserves_masked_edits(monkeypatch, tmp_path, secret_store):
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", tmp_path / "mcp_settings.json")
    original = "https://example.com/mcp?key=private-fixture"
    await mcp.add_server(mcp.AddServerRequest(name="remote", type="http", url=original))
    assert "private-fixture" not in mcp.GLOBAL_MCP_CONFIG.read_text()
    shown = (await mcp.list_servers())["servers"]["remote"]
    assert shown["url"] == "https://example.com/mcp?••••••••"
    assert "private-fixture" not in json.dumps(shown)
    await mcp.update_server("remote", mcp.UpdateServerRequest(type="http", url=shown["url"]))
    integration = MCPIntegration.__new__(MCPIntegration)
    integration.mcp_servers = {}
    integration._load_config_from_dir(tmp_path, "global")
    assert integration.mcp_servers["remote"]["url"] == original


def test_unavailable_secret_store_does_not_write_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(profile_manager, "_keyring_set", lambda _key, _value: False)
    manager = MCPManager(mcp_dir=tmp_path)
    with pytest.raises(ValueError, match="secure"):
        manager.upsert_server("remote", {"type": "http", "url": "https://example.com/mcp?key=secret"})
    assert not manager.config_path.exists()


@pytest.mark.asyncio
async def test_engine_store_failure_does_not_write_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(profile_manager, "_keyring_set", lambda _key, _value: False)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path)
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", tmp_path / "mcp_settings.json")
    with pytest.raises(HTTPException):
        await mcp.add_server(mcp.AddServerRequest(name="remote", type="http", url="https://example.com/mcp?key=secret"))
    assert not mcp.GLOBAL_MCP_CONFIG.exists()
