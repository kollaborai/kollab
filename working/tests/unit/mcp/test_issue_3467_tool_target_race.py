"""A tool call cannot switch servers or schemas during its pre-call hook."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["connection", "schema"])
async def test_target_change_prevents_tool_dispatch(monkeypatch, tmp_path, change):
    calls = []

    class Connection:
        initialized = True

        async def call_tool(self, name, params, timeout=None):
            calls.append(name)
            return {"content": []}

    class EventBus:
        async def emit_with_hooks(self, _event, _payload, **_kwargs):
            if change == "connection":
                integration.server_connections["one"] = Connection()
            else:
                integration.tool_registry["wire"]["definition"]["input_schema"]["required"] = ["changed"]

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path, event_bus=EventBus())
    integration.tool_registry = {"wire": {
        "server": "one", "remote_name": "probe", "enabled": True,
        "definition": {"name": "wire", "input_schema": {"type": "object"}},
    }}
    integration.server_connections["one"] = Connection()
    result = await integration.call_mcp_tool("wire", {})
    assert "error" in result
    assert not calls
