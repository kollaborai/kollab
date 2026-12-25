"""Shutdown retains a server still starting if its close fails."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_shutdown_keeps_failed_inflight_cleanup(monkeypatch, tmp_path):
    class Connection:
        server_name = "one"

        async def close(self):
            raise RuntimeError("fixture server still running")

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    connection = Connection()
    integration._active_connections.add(connection)
    await integration.shutdown()
    assert integration.server_errors["one"] == "server_stop_failed"
    assert integration._pending_mcp_cleanup["one"] is connection
