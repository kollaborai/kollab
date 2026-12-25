"""A real loopback OAuth exchange grants the owning scoped session's tool."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import test_issue_3467_oauth_network as network_fixture

from kollabor.llm.llm_coordinator import LLMService
from kollabor_agent import mcp_integration
from kollabor_agent.tool_executor import ToolExecutor


class _Bus:
    def __init__(self):
        self.service = None
        self.emit_with_hooks = AsyncMock()

    def get_service(self, name):
        return self.service if name == 'llm_service' else None


@pytest.mark.asyncio
async def test_loopback_oauth_grants_a_scoped_session(monkeypatch, tmp_path):
    monkeypatch.delenv('KOLLAB_PLUGIN_RUN_TOOLS', raising=False)
    original_init = mcp_integration.MCPIntegration.__init__
    original_finish = mcp_integration.MCPIntegration._finish_connected_server
    observed = []

    def initialize(integration, *args, **kwargs):
        original_init(integration, *args, **kwargs)
        agent = SimpleNamespace(tools=['file-read'])
        integration._agent_manager = SimpleNamespace(get_active_agent=lambda: agent)
        bus = _Bus()
        integration.event_bus = bus
        executor = ToolExecutor(mcp_integration=integration, event_bus=bus, terminal_timeout=30, mcp_timeout=30)
        executor.set_bundle_scope(['file-read'])
        service = LLMService.__new__(LLMService)
        service.event_bus, service.config, service._first_turn_complete = bus, {}, True
        service.mcp_integration, service.tool_executor = integration, executor
        service._native_tools = SimpleNamespace(load_tools=AsyncMock())
        service.inject_system_message = AsyncMock()
        bus.service = service

    async def finish(integration, server_name, tools):
        await original_finish(integration, server_name, tools)
        alias = next(iter(integration.tool_registry))
        service = integration.event_bus.service
        assert service.tool_executor._check_bundle_scope('mcp_tool', tool_name=alias) is None
        assert alias in [item['name'] for item in integration.get_tool_definitions_for_api()]
        observed.append(server_name)

    monkeypatch.setattr(mcp_integration.MCPIntegration, '__init__', initialize)
    monkeypatch.setattr(mcp_integration.MCPIntegration, '_finish_connected_server', finish)
    await network_fixture.test_loopback_oauth_uses_network_boundary(monkeypatch, tmp_path)
    assert observed == ['protected']
