"""Structured MCP tool results reach the calling agent."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.tool_executor import ToolExecutor


@pytest.mark.asyncio
@pytest.mark.parametrize('content', [[], [{'type': 'text', 'text': 'human-readable'}]])
async def test_structured_result_is_preserved_alongside_text(content):
    payload = {'records': [{'id': 7}], 'next': None}
    call = AsyncMock(return_value={'content': content, 'structuredContent': payload})
    executor = ToolExecutor(
        mcp_integration=SimpleNamespace(call_mcp_tool=call), event_bus=None,
        terminal_timeout=30, mcp_timeout=30,
    )
    result = await executor._execute_mcp_tool({'type': 'mcp_tool', 'id': 'call', 'name': 'tool'})
    assert result.success
    assert json.dumps(payload, ensure_ascii=False) in result.output
    if content:
        assert 'human-readable' in result.output
