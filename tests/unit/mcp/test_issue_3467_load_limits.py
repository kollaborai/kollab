"""On-demand MCP loading respects the same run boundary as invocation."""

from types import SimpleNamespace

import pytest

from kollabor_agent.tool_executor import ToolExecutor


@pytest.mark.asyncio
async def test_loading_an_mcp_tool_cannot_bypass_run_limits(monkeypatch):
    monkeypatch.delenv('KOLLAB_PLUGIN_RUN_TOOLS', raising=False)
    registry = {
        'wire': {
            'server': 'fixture', 'remote_name': 'probe', 'enabled': False,
            'definition': {'name': 'wire', 'parameters': {'type': 'object'}},
        },
    }
    integration = SimpleNamespace(tool_registry=registry, server_connections={'fixture': object()})
    executor = ToolExecutor(mcp_integration=integration, event_bus=None, terminal_timeout=30, mcp_timeout=30)
    executor.set_bundle_scope(['mcp'])
    executor.set_run_tool_scope(['terminal'])
    result = await executor._execute_tool_load({'id': 'load', 'name': 'mcp:fixture:probe'})
    assert not result.success
    assert not registry['wire']['enabled']
