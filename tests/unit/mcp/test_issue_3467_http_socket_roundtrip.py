"""Exercise saved remote MCP settings through real loopback HTTP sockets."""

import asyncio
import socket
from contextlib import contextmanager

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from kollabor_engine.routes import mcp
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool

from kollabor_agent.mcp_integration import MCPIntegration


class ReadyServer(uvicorn.Server):
    def __init__(self, app):
        super().__init__(uvicorn.Config(app, lifespan="off", log_level="critical", access_log=False))
        self.ready = asyncio.Event()

    @contextmanager
    def capture_signals(self):
        yield

    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        self.ready.set()


async def start_server(app):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen(64)
    port = sock.getsockname()[1]
    server = ReadyServer(app)
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        await asyncio.wait_for(server.ready.wait(), 30)
    except BaseException:
        server.should_exit = True
        await asyncio.gather(task, return_exceptions=True)
        sock.close()
        raise
    return server, task, port


@pytest.mark.asyncio
async def test_settings_and_agent_use_real_http_for_remote_tools(monkeypatch, tmp_path):
    monkeypatch.setenv("KOLLAB_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("KOLLAB_NO_KEYRING", "1")
    monkeypatch.setattr(mcp, "GLOBAL_MCP_DIR", tmp_path / "config" / "mcp")
    monkeypatch.setattr(mcp, "GLOBAL_MCP_CONFIG", tmp_path / "config" / "mcp" / "mcp_settings.json")

    async def list_tools(_context, _params):
        return ListToolsResult(tools=[Tool(name="read_probe", inputSchema={"type": "object"})])

    async def call_tool(_context, params):
        return CallToolResult(content=[TextContent(type="text", text=f"socket-proof:{params.name}")])

    manager = StreamableHTTPSessionManager(
        app=Server("fixture", version="1", on_list_tools=list_tools, on_call_tool=call_tool),
        stateless=True, json_response=True,
    )
    engine = FastAPI()
    engine.include_router(mcp.router)

    # A bound method is not reliably auto-detected as ASGI 3 by Uvicorn.
    async def mcp_app(scope, receive, send):
        await manager.handle_request(scope, receive, send)

    servers = []
    integration = None
    async with manager.run():
        try:
            mcp_server, mcp_task, mcp_port = await start_server(mcp_app)
            servers.append((mcp_server, mcp_task))
            engine_server, engine_task, engine_port = await start_server(engine)
            servers.append((engine_server, engine_task))
            endpoint = f"http://127.0.0.1:{mcp_port}/mcp"
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{engine_port}") as client:
                added = await client.post("/mcp/servers", json={"name": "fixture", "type": "http", "url": endpoint})
                assert added.status_code == 201
                saved = await client.get("/mcp/servers")
                assert saved.json()["servers"]["fixture"]["url"] == endpoint

                integration = MCPIntegration(workspace=tmp_path)
                await integration.connect_mcp_server("fixture")
                connection = integration.server_connections["fixture"]
                assert connection.initialized
                assert [tool["name"] for tool in await connection.list_tools()] == ["read_probe"]
                assert len(integration.tool_registry) == 1
                result = await integration.call_mcp_tool(next(iter(integration.tool_registry)), {})
                assert result["content"][0]["text"] == "socket-proof:read_probe"

                assert (await client.delete("/mcp/servers/fixture")).status_code == 409
                await integration.disconnect_mcp_server("fixture")
                assert "fixture" not in integration.server_connections
                assert (await client.delete("/mcp/servers/fixture")).status_code == 200
                assert "fixture" not in (await client.get("/mcp/servers")).json()["servers"]
        finally:
            if integration is not None:
                await integration.shutdown()
            for server, _task in servers:
                server.should_exit = True
            await asyncio.gather(*(task for _server, task in servers))
