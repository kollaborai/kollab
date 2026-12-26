"""Restoring an owned override must hold the mutation lock throughout."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.state import local
from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.asyncio
async def test_capture_and_watch_are_created_under_one_lock(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.session_servers["server"] = {"enabled": False}
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)
    tracker = integration._mcp_mutations
    deepcopy = local.deepcopy
    begin = tracker.begin
    checks = []

    def guarded_copy(value):
        checks.append(("capture", tracker._lock._is_owned()))
        return deepcopy(value)

    def guarded_begin(*args, **kwargs):
        checks.append(("watch", tracker._lock._is_owned()))
        return begin(*args, **kwargs)

    monkeypatch.setattr(local, "deepcopy", guarded_copy)
    monkeypatch.setattr(tracker, "begin", guarded_begin)
    operation = await state.begin_mcp_attach(["server"])
    assert checks == [("capture", True), ("watch", True)]
    assert await state.rollback_mcp_attach(operation) == {"conflicts": []}


@pytest.mark.asyncio
async def test_restore_checks_and_writes_override_under_one_lock(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["server"] = {"type": "http", "url": "https://fixture.invalid/mcp", "enabled": True}
    integration.session_servers["server"] = {"enabled": False, "env": {"SOURCE": "original"}}
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)

    class Connection:
        initialized = True
        close = AsyncMock()

    async def connect(name):
        integration.server_connections[name] = Connection()

    integration._connect_mcp_server_without_reload = connect
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    deepcopy = local.deepcopy
    checked = []

    def guarded_copy(value):
        checked.append(integration._mcp_mutations._lock._is_owned())
        return deepcopy(value)

    monkeypatch.setattr(local, "deepcopy", guarded_copy)
    assert await state.rollback_mcp_attach(operation) == {"conflicts": []}
    assert checked == [True]
    assert integration.session_servers["server"] == {"enabled": False, "env": {"SOURCE": "original"}}


@pytest.mark.asyncio
async def test_confirmation_and_watch_retirement_are_atomic(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["server"] = {"type": "http", "url": "https://fixture.invalid/mcp", "enabled": True}
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)

    class Connection:
        initialized = True
        close = AsyncMock()

    async def connect(name):
        integration.server_connections[name] = Connection()

    integration._connect_mcp_server_without_reload = connect
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    tracker = integration._mcp_mutations
    finish = tracker.finish
    checked = []

    def guarded_finish(token, **kwargs):
        checked.append(tracker._lock._is_owned())
        finish(token, **kwargs)

    monkeypatch.setattr(tracker, "finish", guarded_finish)
    await state.finish_mcp_attach(operation)
    assert checked == [True]
    await integration.shutdown()
