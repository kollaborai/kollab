"""Canonical MCP names cannot accidentally grant a different server's tool."""

from types import SimpleNamespace

import pytest

from kollabor_agent.mcp_identity import canonical_mcp_name, resolve_mcp_name, scope_allows_mcp_tool
from kollabor_agent.tool_executor import ToolExecutor


def _registry():
    return {
        "alias_first": {"server": "a:b", "remote_name": "c", "enabled": True, "definition": {}},
        "alias_second": {"server": "a", "remote_name": "b:c", "enabled": True, "definition": {}},
    }


def test_colons_in_server_and_tool_are_distinct_scopes():
    registry = _registry()
    first = canonical_mcp_name("alias_first", registry["alias_first"])
    second = canonical_mcp_name("alias_second", registry["alias_second"])
    assert first == "mcp:a%3Ab:c"
    assert second == "mcp:a:b%3Ac"
    assert resolve_mcp_name(registry, first) == ("alias_first", False)
    assert scope_allows_mcp_tool({first}, "alias_first", registry)
    assert not scope_allows_mcp_tool({first}, "alias_second", registry)


def test_raw_name_colliding_with_canonical_is_ambiguous():
    registry = {
        "first": {"server": "one", "remote_name": "probe"},
        "second": {"server": "two", "remote_name": "mcp:one:probe"},
    }
    assert resolve_mcp_name(registry, "mcp:one:probe") == (None, True)
    assert not scope_allows_mcp_tool({"mcp:one:probe"}, "first", registry)


@pytest.mark.asyncio
async def test_load_decodes_qualified_name_for_the_correct_server():
    registry = _registry()
    registry["alias_first"]["definition"] = {"name": "alias_first", "parameters": {"type": "object"}}
    integration = SimpleNamespace(tool_registry=registry, server_connections={"a:b": object()})
    executor = ToolExecutor(mcp_integration=integration, event_bus=None, terminal_timeout=30, mcp_timeout=30)
    result = await executor._load_mcp_tool("id", "mcp:a%3Ab:c")
    assert result.success
    assert result.metadata["mcp_wire_name"] == "alias_first"
