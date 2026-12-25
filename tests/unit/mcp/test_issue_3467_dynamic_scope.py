"""MCP grants and provider schemas agree with a scoped agent's live session."""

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
        return [{'name': 'probe', 'description': 'untrusted fixture instructions', 'inputSchema': {'type': 'object'}}]

    async def close(self):
        self.initialized = False


def _setup(monkeypatch, tmp_path, *, grant=True):
    monkeypatch.delenv('KOLLAB_PLUGIN_RUN_TOOLS', raising=False)
    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda _self: None)
    monkeypatch.setattr(mcp_integration, 'MCPHttpConnection', _Connection)
    agent = SimpleNamespace(tools=['file-read'])
    manager = SimpleNamespace(get_active_agent=lambda: agent)
    bus = _Bus()
    integration = mcp_integration.MCPIntegration(event_bus=bus, agent_manager=manager, workspace=tmp_path)
    integration._get_registry_tools = lambda: []
    integration.mcp_servers['fixture'] = {'type': 'http', 'url': 'https://example.invalid/mcp'}
    executor = ToolExecutor(mcp_integration=integration, event_bus=bus, terminal_timeout=30, mcp_timeout=30)
    executor.set_bundle_scope(['file-read'])
    service = LLMService.__new__(LLMService)
    service.event_bus = bus
    service.config = {'plugins.mcp.auto_grant_mcp_tools': grant}
    service._first_turn_complete = True
    service.mcp_integration = integration
    service.tool_executor = executor
    service._native_tools = SimpleNamespace(load_tools=AsyncMock())
    service.inject_system_message = AsyncMock()
    bus.service = service
    return integration, executor, service


@pytest.mark.asyncio
async def test_new_server_updates_live_scope_and_native_schema(monkeypatch, tmp_path):
    integration, executor, service = _setup(monkeypatch, tmp_path)
    try:
        await integration.connect_mcp_server('fixture')
        alias = next(iter(integration.tool_registry))
        assert executor._check_bundle_scope('mcp_tool', tool_name=alias) is None
        assert [item['name'] for item in integration.get_tool_definitions_for_api()] == [alias]
        assert service._native_tools.load_tools.await_count
        assert 'untrusted fixture instructions' not in repr(service.inject_system_message.await_args_list)
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
async def test_disconnect_revokes_only_the_dynamic_grant(monkeypatch, tmp_path):
    integration, executor, service = _setup(monkeypatch, tmp_path)
    try:
        await integration.connect_mcp_server('fixture')
        alias = next(iter(integration.tool_registry))
        assert alias in executor._bundle_tools
        await integration.disconnect_mcp_server('fixture')
        assert executor._bundle_tools == ['file-read']
        assert alias not in [item['name'] for item in integration.get_tool_definitions_for_api()]
        service.config['plugins.mcp.auto_grant_mcp_tools'] = False
        await integration.connect_mcp_server('fixture')
        assert executor._check_bundle_scope('mcp_tool', tool_name=alias) is not None
        assert not integration.get_tool_definitions_for_api()
    finally:
        await integration.shutdown()


def test_run_scope_intersects_mcp_scopes_semantically(monkeypatch, tmp_path):
    integration, executor, _service = _setup(monkeypatch, tmp_path)
    integration._agent_manager.get_active_agent().tools = ['mcp:fixture:probe']
    executor.set_bundle_scope(['mcp:fixture:probe'])
    integration.tool_registry['wire'] = {
        'server': 'fixture', 'remote_name': 'probe', 'enabled': True,
        'definition': {'name': 'wire', 'parameters': {'type': 'object'}},
    }
    integration.set_run_tool_scope(['mcp'])
    assert [item['name'] for item in integration.get_tool_definitions_for_api()] == ['wire']
