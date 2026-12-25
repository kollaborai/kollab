"""A failed attach must restore only session state, never global settings."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from kollabor_engine.routes.sessions import _restore_mcp_settings

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.mcp_manager import MCPManager


@pytest.mark.asyncio
async def test_failed_attach_keeps_a_concurrent_global_enable(monkeypatch, tmp_path):
    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    server = {"type": "http", "url": "https://example.com/mcp", "enabled": False}
    manager.save_config({"servers": {"example": server}})
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["example"] = dict(server)
    integration.session_servers["example"] = {**server, "enabled": True}
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)
    state._mcp_manager = lambda: manager
    state.reload_mcp_servers = AsyncMock(return_value={})
    assert manager.enable_server("example")["success"]

    failures, cancelled = await _restore_mcp_settings(
        SimpleNamespace(session_id="session", state=state), {"example": False}
    )

    assert failures == [] and not cancelled
    assert manager.load_config()["servers"]["example"]["enabled"] is True
    assert integration.session_servers["example"]["enabled"] is False
    snapshot = await state.get_mcp_state()
    assert snapshot.servers[0].enabled is False
