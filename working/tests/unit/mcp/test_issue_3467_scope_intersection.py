"""An MCP bundle and plugin-run scope intersect by server identity."""

import json

import pytest
from test_issue_3467_grant_siblings import _setup

from kollabor_agent.runtime import get_agent_tool_scope


@pytest.mark.asyncio
@pytest.mark.parametrize(
    'declared,limit,allowed',
    [
        (['mcp'], ['mcp:first:probe'], True),
        (['mcp:first:probe'], ['mcp'], True),
        (['mcp:first:probe'], ['mcp:second:probe'], False),
    ],
)
async def test_mcp_scopes_intersect_without_expanding_other_tools(
    monkeypatch, tmp_path, declared, limit, allowed
):
    monkeypatch.setenv('KOLLAB_PLUGIN_RUN_TOOLS', json.dumps(limit))
    integration, executor = _setup(monkeypatch, tmp_path, declared)
    executor.set_bundle_scope(get_agent_tool_scope(integration._agent_manager.get_active_agent()))
    integration.event_bus.service.config['plugins.mcp.auto_grant_mcp_tools'] = False
    try:
        await integration.connect_mcp_server('first')
        alias = next(iter(integration.tool_registry))
        assert (executor._check_bundle_scope('mcp_tool', tool_name=alias) is None) is allowed
        assert bool(integration.get_tool_definitions_for_api()) is allowed
        assert executor._check_bundle_scope('file_read') is not None
    finally:
        await integration.shutdown()
