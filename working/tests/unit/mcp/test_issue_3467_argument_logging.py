"""MCP arguments can contain credentials and must not enter debug logs."""

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.tool_executor import ToolExecutor


@pytest.mark.asyncio
async def test_mcp_argument_values_do_not_enter_debug_logs(caplog):
    call = AsyncMock(return_value={"content": [{"type": "text", "text": "ok"}]})
    executor = ToolExecutor(
        mcp_integration=SimpleNamespace(call_mcp_tool=call),
        event_bus=None,
        terminal_timeout=30,
        mcp_timeout=30,
    )
    with caplog.at_level(logging.DEBUG):
        result = await executor._execute_mcp_tool({
            "type": "mcp_tool", "id": "call", "name": "wire_name",
            "arguments": {"secret": "fixture-private-argument"},
        })
    assert result.success
    call.assert_awaited_once()
    assert "fixture-private-argument" not in caplog.text
