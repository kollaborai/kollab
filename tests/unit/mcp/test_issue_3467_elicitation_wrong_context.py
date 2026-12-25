"""A stale or foreign operation context cannot be reassigned."""

import pytest

from kollabor_agent.mcp_http import MCPHttpConnection


@pytest.mark.asyncio
async def test_foreign_operation_context_never_falls_back():
    first = MCPHttpConnection("one", "https://one.invalid/mcp")
    second = MCPHttpConnection("two", "https://two.invalid/mcp")
    with second._elicitation_operation():
        with first._elicitation_operation():
            assert second._elicitation_operation_owner() is None
