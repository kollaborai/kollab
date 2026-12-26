"""Owned attach RPCs traverse the authenticated local daemon transport."""

import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.daemon_pool import DaemonHandle

import plugins.hub.messenger as messenger
from kollabor.state.handlers import register_state_handlers
from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_rpc import RpcServer
from kollabor_tui.display_tap import DisplayTap


@pytest.mark.asyncio
@pytest.mark.skipif(os.name == "nt", reason="This test uses Unix peer credentials")
@pytest.mark.parametrize("handler_image", ["fixture-image", "replacement-image"])
async def test_owned_attach_is_bound_to_the_socket_daemon_image(monkeypatch, tmp_path, handler_image):
    directory = Path(tempfile.mkdtemp(prefix="k3467-attach-", dir="/tmp"))
    monkeypatch.setattr(messenger, "get_socket_dir", lambda: directory)
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["server"] = {"type": "http", "url": "https://fixture.invalid/mcp", "enabled": True}
    local = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)

    class Connection:
        initialized = True

        def __init__(self):
            self.close = AsyncMock()

    async def connect(name):
        integration.server_connections[name] = Connection()

    integration._connect_mcp_server_without_reload = connect
    rpc = RpcServer()
    register_state_handlers(rpc, local, daemon_image=handler_image)
    server = messenger.AgentSocketServer(agent_id="fixture-image", on_message=None, socket_name="agent")
    server._display_tap = DisplayTap(history_size=10)
    server._rpc_server = rpc
    handle = DaemonHandle("session", "fixture", None)
    try:
        path = await server.start()
        await handle.connect(str(path))
        if handler_image == "fixture-image":
            assert await handle.state.mcp_attach_capabilities()
            operation = await handle.state.reserve_mcp_attach(["server"])
            await handle.state.begin_reserved_mcp_attach(operation, ["server"])
            await handle.state.attach_mcp_server(operation, "server")
            connection = integration.server_connections["server"]
            await handle.state.finish_mcp_attach(operation)
            assert await handle.state.get_mcp_attach_status(operation) == {"status": "confirmed"}
            connection.close.assert_not_awaited()
        else:
            assert not await handle.state.mcp_attach_capabilities()
            with pytest.raises(ValueError, match="confirm"):
                await handle.state.reserve_mcp_attach(["server"])
            assert not integration.session_servers
            assert not integration.server_connections
    finally:
        await integration.shutdown()
        await handle.close(stop_process=False)
        await server.stop()
        directory.rmdir()
