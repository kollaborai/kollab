"""A revoked MCP permission cannot be used by a pending tool call."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_revoked_scope_during_pre_call_hook_prevents_dispatch(monkeypatch, tmp_path):
    calls = []

    class Connection:
        initialized = True

        async def call_tool(self, name, params, timeout=None):
            calls.append(name)
            return {"content": []}

    class EventBus:
        async def emit_with_hooks(self, _event, _payload, **_kwargs):
            integration.set_executor_mcp_bundle_scope([])

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path, event_bus=EventBus())
    integration.tool_registry = {"wire": {
        "server": "one", "remote_name": "probe", "enabled": True,
        "definition": {"name": "wire", "input_schema": {"type": "object"}},
    }}
    integration.server_connections["one"] = Connection()
    integration.set_executor_mcp_bundle_scope(["wire"])
    result = await integration.call_mcp_tool("wire", {})
    assert "error" in result
    assert not calls
