"""MCP session grants remain isolated by server and by run policy."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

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


class _Connection:
    def __init__(self, *_args, **_kwargs):
        self.initialized = False

    async def connect(self):
        return True

    async def initialize(self):
        self.initialized = True
        return True

    async def list_tools(self):
        return [{'name': 'probe', 'inputSchema': {'type': 'object'}}]

    async def close(self):
        self.initialized = False


def _setup(monkeypatch, tmp_path, declared):
    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda _self: None)
    monkeypatch.setattr(mcp_integration, 'MCPHttpConnection', _Connection)
    agent = SimpleNamespace(tools=declared)
    bus = _Bus()
    integration = mcp_integration.MCPIntegration(
        event_bus=bus, agent_manager=SimpleNamespace(get_active_agent=lambda: agent), workspace=tmp_path
    )
    integration._get_registry_tools = lambda: []
    for name in ('first', 'second'):
        integration.mcp_servers[name] = {'type': 'http', 'url': f'https://{name}.invalid/mcp'}
    executor = ToolExecutor(mcp_integration=integration, event_bus=bus, terminal_timeout=30, mcp_timeout=30)
    executor.set_bundle_scope(declared)
    service = LLMService.__new__(LLMService)
    service.event_bus, service.config, service._first_turn_complete = bus, {}, True
    service.mcp_integration, service.tool_executor = integration, executor
    service._native_tools = SimpleNamespace(load_tools=AsyncMock())
    service.inject_system_message = AsyncMock()
    bus.service = service
    return integration, executor


@pytest.mark.asyncio
async def test_disconnect_preserves_the_other_servers_session_grant(monkeypatch, tmp_path):
    monkeypatch.delenv('KOLLAB_PLUGIN_RUN_TOOLS', raising=False)
    integration, executor = _setup(monkeypatch, tmp_path, ['file-read'])
    try:
        await integration.connect_mcp_server('first')
        await integration.connect_mcp_server('second')
        aliases = {item['server']: name for name, item in integration.tool_registry.items()}
        await integration.disconnect_mcp_server('first')
        assert aliases['first'] not in executor._bundle_tools
        assert aliases['second'] in executor._bundle_tools
        assert [item['name'] for item in integration.get_tool_definitions_for_api()] == [aliases['second']]
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
async def test_bulk_grants_do_not_expand_plugin_run_limit(monkeypatch, tmp_path):
    monkeypatch.setenv('KOLLAB_PLUGIN_RUN_TOOLS', json.dumps(['mcp:first:probe']))
    integration, executor = _setup(monkeypatch, tmp_path, ['file-read'])
    try:
        await integration.connect_mcp_server('first')
        await integration.connect_mcp_server('second')
        aliases = {item['server']: name for name, item in integration.tool_registry.items()}
        assert aliases['first'] in executor._bundle_tools
        assert aliases['second'] not in executor._bundle_tools
        assert [item['name'] for item in integration.get_tool_definitions_for_api()] == [aliases['first']]
        assert executor._check_bundle_scope('mcp_tool', tool_name=aliases['second']) is not None
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
async def test_disconnect_preserves_an_explicit_bundle_scope(monkeypatch, tmp_path):
    monkeypatch.delenv('KOLLAB_PLUGIN_RUN_TOOLS', raising=False)
    integration, executor = _setup(monkeypatch, tmp_path, ['mcp:first:probe'])
    try:
        await integration.connect_mcp_server('first')
        await integration.disconnect_mcp_server('first')
        assert executor._bundle_tools == ['mcp:first:probe']
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
async def test_reconnect_clears_grant_when_service_was_missing(monkeypatch, tmp_path):
    monkeypatch.delenv('KOLLAB_PLUGIN_RUN_TOOLS', raising=False)
    integration, executor = _setup(monkeypatch, tmp_path, ['file-read'])
    bus = integration.event_bus
    service = bus.service
    try:
        await integration.connect_mcp_server('first')
        alias = next(iter(integration.tool_registry))
        assert alias in executor._bundle_tools
        bus.service = None
        await integration.disconnect_mcp_server('first')
        bus.service = service
        service.config['plugins.mcp.auto_grant_mcp_tools'] = False
        await integration.connect_mcp_server('first')
        assert executor._check_bundle_scope('mcp_tool', tool_name=alias) is not None
        assert not integration.get_tool_definitions_for_api()
    finally:
        bus.service = service
        await integration.shutdown()
