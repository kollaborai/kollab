"""Scope checks remain safe as plugin tools and server identities change."""

from unittest.mock import AsyncMock

import pytest
from test_issue_3467_scope_name_collisions import _integration

from kollabor_agent import mcp_integration


def test_new_plugin_handler_immediately_hides_an_ambiguous_raw_scope(monkeypatch, tmp_path):
    integration, executor = _integration(monkeypatch, tmp_path, 'custom_handler')
    executor.set_bundle_scope(['custom_handler'])
    assert executor._check_bundle_scope('mcp_tool', tool_name='wire_alias') is None
    executor.register_plugin_handler('custom_handler', AsyncMock())
    assert executor._check_bundle_scope('mcp_tool', tool_name='wire_alias') is not None
    assert not integration.get_tool_definitions_for_api()


def test_plugin_handler_alias_is_also_reserved(monkeypatch, tmp_path):
    integration, executor = _integration(monkeypatch, tmp_path, 'custom-handler')
    executor.register_plugin_handler('custom_handler', AsyncMock())
    executor.set_bundle_scope(['custom-handler'])
    assert executor._check_bundle_scope('mcp_tool', tool_name='wire_alias') is not None
    assert not integration.get_tool_definitions_for_api()


@pytest.mark.asyncio
async def test_wire_alias_cannot_replace_a_builtin_name(monkeypatch, tmp_path):
    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda _self: None)
    monkeypatch.setattr(mcp_integration, '_mcp_tool_id', lambda *_args: 'file_read')
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    assert not await integration.register_mcp_tool('probe', 'fixture')
    assert not integration.tool_registry


def test_ambiguous_wire_alias_is_not_exposed_without_a_scope(monkeypatch, tmp_path):
    integration, executor = _integration(monkeypatch, tmp_path, 'probe')
    integration.tool_registry['other'] = {
        'server': 'second', 'remote_name': 'wire_alias', 'enabled': True,
        'definition': {'name': 'other', 'parameters': {'type': 'object'}},
    }
    executor.clear_bundle_scope()
    assert [item['name'] for item in integration.get_tool_definitions_for_api()] == ['other']
