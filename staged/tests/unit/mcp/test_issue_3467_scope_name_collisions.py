"""MCP scope names must not alias built-in or plugin tool permissions."""

from unittest.mock import AsyncMock

import pytest

from kollabor_agent.mcp_identity import resolve_mcp_name
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.tool_executor import ToolExecutor


def _integration(monkeypatch, tmp_path, raw):
    monkeypatch.delenv('KOLLAB_PLUGIN_RUN_TOOLS', raising=False)
    monkeypatch.setattr(MCPIntegration, '_load_mcp_config', lambda _self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.tool_registry = {
        'wire_alias': {
            'server': 'fixture', 'remote_name': raw, 'enabled': True,
            'definition': {'name': 'wire_alias', 'parameters': {'type': 'object'}},
        }
    }
    integration._get_registry_tools = lambda: []
    executor = ToolExecutor(mcp_integration=integration, event_bus=None, terminal_timeout=30, mcp_timeout=30)
    return integration, executor


@pytest.mark.parametrize('name', ['file-read', 'file_read', 'read'])
def test_builtin_names_do_not_authorize_same_named_server_tool(monkeypatch, tmp_path, name):
    integration, executor = _integration(monkeypatch, tmp_path, name)
    executor.set_bundle_scope([name])
    assert executor._check_bundle_scope('mcp_tool', tool_name='wire_alias') is not None
    assert not integration.get_tool_definitions_for_api()
    assert resolve_mcp_name(integration.tool_registry, name) == (None, True)
    executor.set_bundle_scope([f'mcp:fixture:{name}'])
    assert executor._check_bundle_scope('mcp_tool', tool_name='wire_alias') is None
    assert [item['name'] for item in integration.get_tool_definitions_for_api()] == ['wire_alias']


def test_plugin_handler_name_does_not_authorize_same_named_server_tool(monkeypatch, tmp_path):
    integration, executor = _integration(monkeypatch, tmp_path, 'custom_handler')
    executor.register_plugin_handler('custom_handler', AsyncMock())
    executor.set_bundle_scope(['custom_handler'])
    assert executor._check_bundle_scope('mcp_tool', tool_name='wire_alias') is not None
    assert not integration.get_tool_definitions_for_api()
    executor.set_bundle_scope(['mcp:fixture:custom_handler'])
    assert executor._check_bundle_scope('mcp_tool', tool_name='wire_alias') is None
