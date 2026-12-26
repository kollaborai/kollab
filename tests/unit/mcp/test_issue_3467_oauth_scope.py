"""OAuth-connected MCP tools follow the same scoped-session grant path."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from kollabor.llm.llm_coordinator import LLMService
from kollabor_agent import mcp_integration
from kollabor_agent.tool_executor import ToolExecutor


class _Bus:
    def __init__(self):
        self.service = None
        self.emit_with_hooks = AsyncMock()

    def get_service(self, name):
        return self.service if name == 'llm_service' else None


def _setup(monkeypatch, tmp_path):
    monkeypatch.delenv('KOLLAB_PLUGIN_RUN_TOOLS', raising=False)
    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda _self: None)
    bus = _Bus()
    integration = mcp_integration.MCPIntegration(
        event_bus=bus, workspace=tmp_path,
        agent_manager=SimpleNamespace(get_active_agent=lambda: SimpleNamespace(tools=['file-read'])),
    )
    integration._get_registry_tools = lambda: []
    integration.mcp_servers['fixture'] = {'type': 'http', 'url': 'https://example.invalid/mcp'}
    executor = ToolExecutor(mcp_integration=integration, event_bus=bus, terminal_timeout=30, mcp_timeout=30)
    executor.set_bundle_scope(['file-read'])
    service = LLMService.__new__(LLMService)
    service.event_bus, service.config, service._first_turn_complete = bus, {}, True
    service.mcp_integration, service.tool_executor = integration, executor
    service._native_tools = SimpleNamespace(load_tools=AsyncMock())
    service.inject_system_message = AsyncMock()
    bus.service = service
    return integration, executor


def _connected(integration, connection=None):
    if connection is None:
        connection = SimpleNamespace(initialized=True, close=AsyncMock())
    else:
        connection.initialized = True
        connection.close = AsyncMock()
    integration.server_connections['fixture'] = connection
    integration.tool_registry['wire'] = {
        'server': 'fixture', 'remote_name': 'probe', 'enabled': True,
        'definition': {'name': 'wire', 'parameters': {'type': 'object'}},
    }
    return [{'name': 'wire'}]


@pytest.mark.asyncio
async def test_completed_oauth_grants_the_scoped_agent(monkeypatch, tmp_path):
    integration, executor = _setup(monkeypatch, tmp_path)
    tools = _connected(integration)

    async def connected():
        return tools

    task = asyncio.create_task(connected())
    authorization = SimpleNamespace(complete=MagicMock())
    integration._oauth_attempts['attempt'] = ('fixture', authorization, task)
    try:
        result = await integration.complete_mcp_authorization('attempt', 'fixture-code', 'fixture-state')
        assert result['status'] == 'connected'
        assert executor._check_bundle_scope('mcp_tool', tool_name='wire') is None
        assert [item['name'] for item in integration.get_tool_definitions_for_api()] == ['wire']
    finally:
        integration._oauth_attempts.clear()
        await integration.shutdown()


@pytest.mark.asyncio
async def test_reused_authorization_grants_the_scoped_agent(monkeypatch, tmp_path):
    integration, executor = _setup(monkeypatch, tmp_path)

    class Authorization:
        def __init__(self, *_args, **_kwargs):
            self.provider = object()

        async def challenge(self):
            await asyncio.Event().wait()

        def cancel(self):
            pass

    async def connect(_server, _url, connection_override=None):
        return _connected(integration, connection_override)

    monkeypatch.setattr(mcp_integration, 'MCPAuthorization', Authorization)
    monkeypatch.setattr(integration, '_connect_and_list_tools', connect)
    try:
        result = await integration.begin_mcp_authorization('fixture', 'http://127.0.0.1:12345/callback')
        assert result['status'] == 'connected'
        assert executor._check_bundle_scope('mcp_tool', tool_name='wire') is None
        assert [item['name'] for item in integration.get_tool_definitions_for_api()] == ['wire']
    finally:
        await integration.shutdown()
