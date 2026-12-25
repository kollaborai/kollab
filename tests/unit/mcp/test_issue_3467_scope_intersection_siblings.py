"""MCP scope identity also applies to loading, grants and agent switches."""

import json
from types import SimpleNamespace

import pytest
from test_issue_3467_grant_siblings import _setup

from kollabor_agent.runtime import get_agent_tool_scope


@pytest.mark.asyncio
async def test_load_and_session_grants_preserve_independent_mcp_scope(monkeypatch, tmp_path):
    monkeypatch.setenv('KOLLAB_PLUGIN_RUN_TOOLS', json.dumps(['mcp:first:probe']))
    integration, executor = _setup(monkeypatch, tmp_path, ['mcp'])
    executor.set_bundle_scope(get_agent_tool_scope(integration._agent_manager.get_active_agent()))
    try:
        await integration.connect_mcp_server('first')
        alias = next(iter(integration.tool_registry))
        assert alias not in executor._bundle_tools
        result = await executor._execute_tool_load({'id': 'load', 'name': 'mcp:first:probe'})
        assert result.success
        executor.update_bundle_scope([*executor._bundle_tools, 'file-read'])
        assert executor._check_bundle_scope('mcp_tool', tool_name=alias) is None
        assert executor._check_bundle_scope('file_read') is not None
        executor._enforce_bundle_scope = False
        assert executor._check_bundle_scope('file_read') is not None
        executor._enforce_bundle_scope = True
        executor.set_bundle_scope(get_agent_tool_scope(SimpleNamespace(tools=['terminal'])))
        assert executor._check_bundle_scope('mcp_tool', tool_name=alias) is not None
        assert not integration.get_tool_definitions_for_api()
    finally:
        await integration.shutdown()
