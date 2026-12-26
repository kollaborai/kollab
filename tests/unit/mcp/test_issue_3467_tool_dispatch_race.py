"""A changed tool must not run after an awaited pre-call hook."""

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["removed", "disabled", "replaced"])
async def test_tool_change_during_pre_call_hook_prevents_dispatch(monkeypatch, tmp_path, change):
    calls = []

    class Connection:
        initialized = True

        async def call_tool(self, name, params, timeout=None):
            calls.append(name)
            return {"content": []}

    class EventBus:
        async def emit_with_hooks(self, _event, _payload, **_kwargs):
            if change == "removed":
                integration.tool_registry.pop("wire")
            elif change == "disabled":
                integration.tool_registry["wire"]["enabled"] = False
            else:
                integration.tool_registry["wire"] = {**integration.tool_registry["wire"]}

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
