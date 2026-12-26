"""Session MCP mutations serialize with snapshots and reloads."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.xfail(strict=True, reason="Session enable does not take the MCP reload lock")
@pytest.mark.asyncio
async def test_session_enable_waits_for_snapshot_lock(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["example"] = {"type": "http", "url": "https://fixture.invalid/mcp"}
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)
    started = asyncio.Event()

    async def enable():
        started.set()
        await state.enable_mcp_server("example", persist=False)

    async with integration._mcp_reload_lock():
        task = asyncio.create_task(enable())
        await started.wait()
        assert "example" not in integration.session_servers
    await task
    assert integration.session_servers["example"]["enabled"] is True


@pytest.mark.xfail(strict=True, reason="Client MCP configuration does not take the MCP reload lock")
@pytest.mark.asyncio
async def test_client_configuration_waits_for_snapshot_lock(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.discover_mcp_servers = AsyncMock(return_value={})
    integration._refresh_native_tools_after_reload = AsyncMock()
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)
    started = asyncio.Event()

    async def configure():
        started.set()
        await state.configure_client_mcp([{"name": "example", "command": "fixture"}])

    async with integration._mcp_reload_lock():
        task = asyncio.create_task(configure())
        await started.wait()
        assert "example" not in integration.session_servers
    await task
    assert integration.session_servers["example"]["enabled"] is True
