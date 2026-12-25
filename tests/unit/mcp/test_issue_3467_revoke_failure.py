"""A transient service outage cannot leave a disconnected MCP grant active."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.llm.llm_coordinator import LLMService
from kollabor_agent import mcp_integration
from kollabor_agent.tool_executor import ToolExecutor


class _Bus:
    def __init__(self):
        self.service = None
        self.fail = False
        self.emit_with_hooks = AsyncMock()

    def get_service(self, name):
        if name == 'llm_service' and self.fail:
            raise RuntimeError('fixture unavailable')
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


@pytest.mark.asyncio
async def test_reconnect_clears_a_grant_after_service_outage(monkeypatch, tmp_path):
    monkeypatch.delenv('KOLLAB_PLUGIN_RUN_TOOLS', raising=False)
    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda _self: None)
    monkeypatch.setattr(mcp_integration, 'MCPHttpConnection', _Connection)
    bus = _Bus()
    agent = SimpleNamespace(tools=['file-read'])
    integration = mcp_integration.MCPIntegration(
        event_bus=bus, agent_manager=SimpleNamespace(get_active_agent=lambda: agent), workspace=tmp_path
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
    try:
        await integration.connect_mcp_server('fixture')
        alias = next(iter(integration.tool_registry))
        assert alias in executor._bundle_tools
        bus.fail = True
        await integration.disconnect_mcp_server('fixture')
        bus.fail = False
        service.config['plugins.mcp.auto_grant_mcp_tools'] = False
        await integration.connect_mcp_server('fixture')
        assert executor._check_bundle_scope('mcp_tool', tool_name=alias) is not None
        assert not integration.get_tool_definitions_for_api()
    finally:
        bus.fail = False
        await integration.shutdown()
