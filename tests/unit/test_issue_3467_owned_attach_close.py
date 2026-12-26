"""An owned attach must retain failed close evidence for retry."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


class FailedCloseReportedAsSuccess(AssertionError):
    """Rollback claimed a connection stopped when it did not."""


@pytest.mark.xfail(strict=True, raises=FailedCloseReportedAsSuccess, reason="Failed close is not retained")
@pytest.mark.asyncio
async def test_failed_close_remains_retryable(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["server"] = {"type": "http", "url": "https://fixture.invalid/mcp", "enabled": True}
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)

    class Connection:
        initialized = True

        def __init__(self):
            self.close = AsyncMock(side_effect=[RuntimeError("fixture"), None])

    async def connect(name):
        integration.server_connections[name] = Connection()

    integration._connect_mcp_server_without_reload = connect
    operation = await state.begin_mcp_attach(["server"])
    await state.attach_mcp_server(operation, "server")
    connection = integration.server_connections["server"]
    first = await state.rollback_mcp_attach(operation)
    if first != {"conflicts": ["server"]}:
        raise FailedCloseReportedAsSuccess("Failed close was reported as successful")
    assert integration._pending_mcp_cleanup["server"] is connection
    assert await state.rollback_mcp_attach(operation) == {"conflicts": []}
    assert "server" not in integration._pending_mcp_cleanup
    assert connection.close.await_count == 2
    assert "server" not in integration.session_servers
