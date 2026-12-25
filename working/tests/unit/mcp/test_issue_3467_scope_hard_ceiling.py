"""Session changes cannot enlarge the plugin run's tool limit."""

import json

import pytest
from test_issue_3467_grant_siblings import _setup

from kollabor_agent.runtime import get_agent_tool_scope


@pytest.mark.asyncio
async def test_session_tool_addition_respects_plugin_limit(monkeypatch, tmp_path):
    monkeypatch.setenv('KOLLAB_PLUGIN_RUN_TOOLS', json.dumps(['mcp:first:probe']))
    integration, executor = _setup(monkeypatch, tmp_path, ['mcp'])
    executor.set_bundle_scope(get_agent_tool_scope(integration._agent_manager.get_active_agent()))
    try:
        await integration.connect_mcp_server('first')
        alias = next(iter(integration.tool_registry))
        assert executor._check_bundle_scope('mcp_tool', tool_name=alias) is None
        executor.update_bundle_scope([*executor._bundle_tools, 'file-read'])
        assert executor._check_bundle_scope('file_read') is not None
    finally:
        await integration.shutdown()
