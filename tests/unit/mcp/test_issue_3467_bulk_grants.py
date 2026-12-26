"""Connecting an MCP server refreshes scoped tool schemas once per batch."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor.llm.llm_coordinator import LLMService
from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.tool_executor import ToolExecutor


class _Bus:
    def __init__(self):
        self.service = None

    def get_service(self, name):
        return self.service if name == 'llm_service' else None


@pytest.mark.asyncio
async def test_many_tools_are_granted_in_one_refresh(monkeypatch, tmp_path):
    monkeypatch.delenv('KOLLAB_PLUGIN_RUN_TOOLS', raising=False)
    monkeypatch.setattr(MCPIntegration, '_load_mcp_config', lambda _self: None)
    bus = _Bus()
    integration = MCPIntegration(event_bus=bus, workspace=tmp_path)
    integration.server_connections['fixture'] = SimpleNamespace(initialized=True)
    integration.tool_registry = {
        f'wire_{index}': {
            'server': 'fixture', 'remote_name': f'tool_{index}', 'enabled': True,
            'definition': {'name': f'wire_{index}', 'parameters': {'type': 'object'}},
        }
        for index in range(25)
    }
    executor = ToolExecutor(mcp_integration=integration, event_bus=bus, terminal_timeout=30, mcp_timeout=30)
    executor.set_bundle_scope(['file-read'])
    service = LLMService.__new__(LLMService)
    service.event_bus = bus
    service.config = {}
    service._first_turn_complete = True
    service.mcp_integration = integration
    service.tool_executor = executor
    service._native_tools = SimpleNamespace(load_tools=AsyncMock())
    service.inject_system_message = AsyncMock()
    bus.service = service

    await integration._auto_grant_mcp_tools('fixture', [{'name': name} for name in integration.tool_registry])

    assert len(executor._bundle_tools) == 26
    service._native_tools.load_tools.assert_awaited_once()
    service.inject_system_message.assert_awaited_once()
