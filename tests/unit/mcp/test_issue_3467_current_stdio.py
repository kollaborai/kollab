"""A local MCP server negotiates the current protocol through the integration."""

import os
import shlex
import subprocess
import sys

import pytest

from kollabor_agent.mcp_integration import MCPIntegration


_SERVER = '''
import asyncio
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import ListToolsResult, Tool
async def tools(_context, _params):
    return ListToolsResult(tools=[Tool(name='probe', inputSchema={'type': 'object'})])
async def main():
    server = Server('fixture', version='1', on_list_tools=tools)
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())
asyncio.run(main())
'''


@pytest.mark.asyncio
async def test_current_local_server_negotiates_through_integration(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, '_load_mcp_config', lambda _self: None)
    script = tmp_path / 'server.py'
    script.write_text(_SERVER)
    command = [sys.executable, '-u', str(script)]
    encoded = subprocess.list2cmdline(command) if os.name == 'nt' else shlex.join(command)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers['fixture'] = {'type': 'stdio', 'command': encoded}
    try:
        tools = await integration._connect_and_list_tools('fixture', encoded)
        connection = integration.server_connections['fixture']
        assert connection.protocol_version == '2026-07-28'
        assert [tool['name'] for tool in tools] == list(integration.tool_registry)
    finally:
        await integration.shutdown()
