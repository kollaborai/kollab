"""Encoded MCP media must not be flattened into conversation text."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from kollabor_agent.tool_executor import ToolExecutor


@pytest.mark.asyncio
async def test_binary_blocks_are_not_written_as_encoded_text():
    encoded = "fixture-encoded-media-do-not-log"
    result = {"content": [
        {"type": "text", "text": "Summary"},
        {"type": "image", "mimeType": "image/png", "data": encoded},
        {"type": "audio", "mimeType": "audio/wav", "data": encoded},
        {"type": "resource", "resource": {"uri": "docs://report", "mimeType": "text/plain", "text": "Report text"}},
        {"type": "resource", "resource": {"uri": "docs://blob", "mimeType": "application/octet-stream",
                                          "blob": encoded}},
    ]}
    executor = ToolExecutor(mcp_integration=SimpleNamespace(call_mcp_tool=AsyncMock(return_value=result)),
                            event_bus=None, terminal_timeout=30, mcp_timeout=30)
    answer = await executor._execute_mcp_tool({"type": "mcp_tool", "id": "call", "name": "tool"})
    assert answer.success
    assert "Summary" in answer.output and "Report text" in answer.output
    assert "image/png" in answer.output and "audio/wav" in answer.output
    assert encoded not in answer.output
