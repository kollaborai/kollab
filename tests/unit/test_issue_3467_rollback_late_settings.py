"""Rollback must not overwrite settings changed while a connection closes."""

import asyncio
from types import SimpleNamespace

import pytest

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
async def test_later_settings_survive_awaited_connection_close(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["server"] = {"type": "http", "url": "https://fixture.invalid/mcp", "enabled": True}
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)
    entered, release = asyncio.Event(), asyncio.Event()

    class Connection:
        initialized = True

        async def close(self):
            entered.set()
            await release.wait()

    async def connect(name):
        integration.server_connections[name] = Connection()

    integration._connect_mcp_server_without_reload = connect
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    integration.note_dynamic_mcp_grant("server")
    task = asyncio.create_task(state.rollback_mcp_attach(operation))
    try:
        await entered.wait()
        integration.session_servers["server"] = {"enabled": True, "env": {"SOURCE": "later"}}
        release.set()
        assert await task == {"conflicts": ["server"]}
        assert integration.session_servers["server"] == {"enabled": True, "env": {"SOURCE": "later"}}
        assert "server" in integration._pending_mcp_revocations
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        await integration.shutdown()
