"""A dynamic MCP grant cannot bypass a plugin run's own tool limit."""

import json
from types import SimpleNamespace

from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.tool_executor import ToolExecutor


def test_plugin_run_limit_remains_a_hard_boundary(monkeypatch, tmp_path):
    monkeypatch.setenv('KOLLAB_PLUGIN_RUN_TOOLS', json.dumps(['terminal']))
    monkeypatch.setattr(MCPIntegration, '_load_mcp_config', lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path, agent_manager=SimpleNamespace(
        get_active_agent=lambda: SimpleNamespace(tools=['file-read'])
    ))
    integration._get_registry_tools = lambda: []
    integration.tool_registry['wire'] = {
        'server': 'fixture', 'remote_name': 'probe', 'enabled': True,
        'definition': {'name': 'wire', 'parameters': {'type': 'object'}},
    }
    executor = ToolExecutor(mcp_integration=integration, event_bus=None, terminal_timeout=30, mcp_timeout=30)
    executor.set_bundle_scope(['wire'])
    assert executor._check_bundle_scope('mcp_tool', tool_name='wire') is not None
    assert not integration.get_tool_definitions_for_api()
