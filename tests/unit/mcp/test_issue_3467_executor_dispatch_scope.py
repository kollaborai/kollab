"""MCP dispatch reads the active executor's live scope."""

import pytest

from kollabor_agent import mcp_integration
from kollabor_agent.tool_executor import ToolExecutor


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["bundle", "run"])
async def test_executor_scope_revoked_during_pre_call_hook(monkeypatch, tmp_path, scope):
    calls = []

    class Connection:
        initialized = True

        async def call_tool(self, name, params, timeout=None):
            calls.append(name)
            return {"content": []}

    class EventBus:
        async def emit_with_hooks(self, _event, _payload, **_kwargs):
            if scope == "bundle":
                executor.set_bundle_scope([])
            else:
                executor.set_run_tool_scope([])

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path, event_bus=EventBus())
    integration.tool_registry = {"wire": {
        "server": "one", "remote_name": "probe", "enabled": True,
        "definition": {"name": "wire", "input_schema": {"type": "object"}},
    }}
    integration.server_connections["one"] = Connection()
    executor = ToolExecutor(mcp_integration=integration, event_bus=None, terminal_timeout=30, mcp_timeout=30)
    executor.set_bundle_scope(["wire"])
    executor.set_run_tool_scope(["wire"])
    result = await integration.call_mcp_tool("wire", {})
    assert "error" in result
    assert not calls
