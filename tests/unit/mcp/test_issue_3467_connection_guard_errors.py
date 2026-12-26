"""Connection guard errors are actionable and do not leak local paths."""

import pytest

import kollabor_agent.mcp_integration as module
from kollabor_agent.mcp_connection_lease import MCPConnectionBusy


@pytest.mark.asyncio
@pytest.mark.parametrize("failure,code", [
    (MCPConnectionBusy("fixture-private-path"), "connection_guard_busy"),
    (OSError("fixture-private-path"), "connection_guard_unavailable"),
])
async def test_connection_guard_failure_is_reported_without_opening_server(monkeypatch, tmp_path, failure, code):
    class Registry:
        def __init__(self, *_args):
            pass

        async def acquire(self):
            raise failure

    monkeypatch.setattr(module, "MCPConnectionRegistry", Registry)
    monkeypatch.setattr(module.MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = module.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["fixture"] = {"type": "http", "url": "https://example.test/mcp"}
    tools = await integration._connect_and_list_tools("fixture", "https://example.test/mcp")
    assert tools == []
    assert integration.server_errors["fixture"] == code
    assert "fixture-private-path" not in integration.start_errors["fixture"]
    assert "fixture" not in integration.server_connections
