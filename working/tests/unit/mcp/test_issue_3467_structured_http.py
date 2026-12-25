"""A real SDK HTTP server's structured result reaches the agent tool path."""

import json

import httpx2
import pytest
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import CallToolResult, ListToolsResult, Tool

from kollabor_agent import mcp_integration
from kollabor_agent.mcp_http import MCPHttpConnection
from kollabor_agent.tool_executor import ToolExecutor


@pytest.mark.asyncio
async def test_structured_http_result_reaches_tool_executor(monkeypatch, tmp_path):
    payload = {'records': [{'id': 7}], 'next': None}

    async def list_tools(_context, _params):
        return ListToolsResult(tools=[Tool(name='read', inputSchema={'type': 'object'})])

    async def call_tool(_context, _params):
        return CallToolResult(content=[], structuredContent=payload)

    server = Server('fixture', version='1', on_list_tools=list_tools, on_call_tool=call_tool)
    manager = StreamableHTTPSessionManager(app=server, stateless=True, json_response=True)
    monkeypatch.setattr(mcp_integration.MCPIntegration, '_load_mcp_config', lambda self: None)
    monkeypatch.setattr(
        mcp_integration, 'MCPHttpConnection',
        lambda name, url: MCPHttpConnection(name, url, http_transport=httpx2.ASGITransport(app=manager.handle_request)),
    )
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    integration.mcp_servers['fixture'] = {'type': 'http', 'url': 'http://localhost/mcp'}
    async with manager.run():
        try:
            await integration.connect_mcp_server('fixture')
            name = next(iter(integration.tool_registry))
            executor = ToolExecutor(mcp_integration=integration, event_bus=None, terminal_timeout=30, mcp_timeout=30)
            result = await executor._execute_mcp_tool({'type': 'mcp_tool', 'id': 'call', 'name': name})
            assert result.success
            assert json.loads(result.output) == payload
        finally:
            await integration.shutdown()
