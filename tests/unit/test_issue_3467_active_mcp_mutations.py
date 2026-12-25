"""A live HTTP session must not lose its credential-owning configuration."""

import asyncio
import json
import threading

import httpx
import pytest
from fastapi import FastAPI
from kollabor_engine.routes import mcp

import kollabor_agent.mcp_manager as manager_module
from kollabor_agent.mcp_connection_lease import MCPConnectionBusy, MCPConnectionRegistry
from kollabor_agent.mcp_manager import MCPManager
from kollabor_config.managed_config import ManagedConfig
from plugins.hub import config_sync as cs


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["change", "delete"])
async def test_engine_preserves_server_while_other_session_is_live(monkeypatch, tmp_path, operation):
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path / "mcp")
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", tmp_path / "mcp" / "mcp_settings.json")
    monkeypatch.setattr(mcp, "get_config_directory", lambda: tmp_path)
    endpoint = "https://server.example/mcp"
    app = FastAPI()
    app.include_router(mcp.router)
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", endpoint)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://engine") as client:
        added = await client.post("/mcp/servers", json={"name": "fixture", "type": "http", "url": endpoint})
        assert added.status_code == 201
        async with registry.connection():
            result = (await client.delete("/mcp/servers/fixture") if operation == "delete" else
                      await client.put("/mcp/servers/fixture", json={"type": "http", "url": "https://other.example/mcp"}))
        assert result.status_code == 409
        assert (await client.get("/mcp/servers")).json()["servers"]["fixture"]["url"] == endpoint


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["change", "delete"])
async def test_sync_preserves_server_while_other_session_is_live(tmp_path, operation):
    root = tmp_path / "secondary"
    (root / "mcp").mkdir(parents=True)
    (root / "config.json").write_text("{}")
    original = {"type": "http", "url": "https://server.example/mcp", "enabled": True}
    settings = root / "mcp" / "mcp_settings.json"
    settings.write_text(json.dumps({"servers": {"fixture": original}}))
    incoming = ({"fixture": {"type": "http", "url": "https://other.example/mcp"}}
                if operation == "change" else {})
    record = ManagedConfig(primary_key="a" * 64, primary_name="primary", mcp_servers=("fixture",))
    receiver = cs.Receiver(None, root=root)
    registry = MCPConnectionRegistry(root / "oauth", "fixture", original["url"])
    async with registry.connection():
        result = await asyncio.to_thread(receiver._apply_core, {"config": {}, "mcp": incoming, "keep": []},
                                         record, "a" * 64, "primary", 1, "b" * 64)
    assert json.loads(settings.read_text())["servers"]["fixture"] == original
    assert result.local_credentials_mcp == ("fixture",)


@pytest.mark.asyncio
async def test_command_writers_preserve_server_while_other_session_is_live(tmp_path, monkeypatch):
    monkeypatch.setattr(manager_module, "get_config_directory", lambda: tmp_path)
    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    endpoint = "https://server.example/mcp"
    manager.upsert_server("fixture", {"type": "http", "url": endpoint, "enabled": True})
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", endpoint)
    async with registry.connection():
        with pytest.raises(ValueError):
            manager.remove_server("fixture")
        with pytest.raises(ValueError):
            manager.upsert_server("fixture", {"type": "http", "url": "https://other.example/mcp"})
        with pytest.raises(ValueError):
            manager.save_config({"servers": {}})
        with pytest.raises(ValueError):
            manager.save_config({"servers": {"fixture": {"type": "http", "url": "https://other.example/mcp"}}})
    assert manager.load_config()["servers"]["fixture"]["url"] == endpoint


@pytest.mark.asyncio
async def test_engine_holds_definition_guard_until_save_finishes(monkeypatch, tmp_path):
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path / "mcp")
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", tmp_path / "mcp" / "mcp_settings.json")
    monkeypatch.setattr(mcp, "get_config_directory", lambda: tmp_path)
    endpoint = "https://server.example/mcp"
    app = FastAPI()
    app.include_router(mcp.router)
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", endpoint)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://engine") as client:
        await client.post("/mcp/servers", json={"name": "fixture", "type": "http", "url": endpoint})
        entered, release = threading.Event(), threading.Event()
        save = mcp._save_mcp_config

        def blocked_save(config):
            entered.set()
            if not release.wait(timeout=30):
                raise TimeoutError("fixture save was not released")
            save(config)

        monkeypatch.setattr(mcp, "_save_mcp_config", blocked_save)
        task = asyncio.create_task(client.put(
            "/mcp/servers/fixture", json={"type": "http", "url": "https://other.example/mcp"},
        ))
        try:
            assert await asyncio.wait_for(asyncio.to_thread(entered.wait), timeout=30)
            with pytest.raises(MCPConnectionBusy):
                async with registry.connection():
                    pass
        finally:
            release.set()
        assert (await task).status_code == 200
