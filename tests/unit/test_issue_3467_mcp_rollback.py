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
        SimpleNamespace(session_id="session", state=state),
        {"example": {"override": None, "connected": False}},
    )

    assert failures == [] and not cancelled
    assert manager.load_config()["servers"]["example"]["enabled"] is True
    assert "example" not in integration.session_servers
    state.reload_mcp_servers.assert_not_awaited()


@pytest.mark.asyncio
async def test_captured_override_restores_explicit_session_disconnect(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    config = {"type": "http", "url": "https://example.com/mcp?private=fixture", "enabled": True}
    integration.mcp_servers["example"] = config
    integration.session_servers["example"] = {**config, "enabled": False}
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)
    captured = await state.capture_mcp_overrides(["example", "other"])
    assert captured == {
        "example": {"override": False, "connected": False},
        "other": {"override": None, "connected": False},
    }
    assert "fixture" not in repr(captured)
    integration.session_servers["example"]["enabled"] = True
    await state.restore_mcp_overrides(captured)
    assert integration.session_servers["example"]["enabled"] is False
    assert (await state.get_mcp_state()).servers[0].enabled is False


@pytest.mark.asyncio
async def test_override_snapshot_and_restore_cross_rpc_without_credentials(monkeypatch, tmp_path):
    from kollabor.state.handlers import register_state_handlers
    from kollabor.state.remote import RemoteStateService

    class Bridge:
        def __init__(self):
            self.handlers = {}

        def register(self, name, handler):
            self.handlers[name] = handler

        async def call(self, name, params, timeout=None):
            return await self.handlers[name](params)

    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    config = {"type": "http", "url": "https://example.com/mcp?private=fixture", "enabled": True}
    integration.mcp_servers["example"] = config
    integration.session_servers["example"] = {**config, "enabled": False}
    local = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)
    bridge = Bridge()
    register_state_handlers(bridge, local)
    remote = RemoteStateService(bridge)
    captured = await remote.capture_mcp_overrides(["example", "new"])
    assert captured == {
        "example": {"override": False, "connected": False},
        "new": {"override": None, "connected": False},
    }
    assert "fixture" not in repr(captured)
    integration.session_servers["example"]["enabled"] = True
    integration.session_servers["new"] = {"enabled": True}
    await remote.restore_mcp_overrides(captured)
    assert integration.session_servers["example"]["enabled"] is False
    assert "new" not in integration.session_servers


@pytest.mark.asyncio
async def test_invalid_restore_does_not_partially_change_other_overrides(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.session_servers["existing"] = {"enabled": True}
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)
    with pytest.raises(ValueError):
        await state.restore_mcp_overrides({
            "existing": {"override": False, "connected": False},
            "missing": {"override": True, "connected": False},
        })
    assert integration.session_servers == {"existing": {"enabled": True}}


@pytest.mark.asyncio
async def test_restore_disconnects_only_new_connection(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers.update({"existing": {"enabled": True}, "added": {"enabled": True}})
    class Connection:
        initialized = True

        def __init__(self):
            self.close = AsyncMock()

    existing = Connection()
    added = Connection()
    integration.server_connections["existing"] = existing
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)
    previous = await state.capture_mcp_overrides(["existing", "added"])
    integration.server_connections["added"] = added
    integration.session_servers["added"] = {"enabled": True}

    await state.restore_mcp_overrides(previous)

    assert integration.server_connections == {"existing": existing}
    existing.close.assert_not_awaited()
    added.close.assert_awaited_once()
    assert "added" not in integration.session_servers


@pytest.mark.asyncio
async def test_restore_reports_lost_connection_but_restores_other_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers.update({"lost": {"enabled": True}, "added": {"enabled": True}})
    integration.session_servers["added"] = {"enabled": True}
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)

    with pytest.raises(RuntimeError, match="could not be fully restored"):
        await state.restore_mcp_overrides({
            "lost": {"override": None, "connected": True},
            "added": {"override": None, "connected": False},
        })

    assert "added" not in integration.session_servers
