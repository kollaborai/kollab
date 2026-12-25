"""A scope string must not grant a wire alias that another tool uses as a raw name."""

from kollabor_agent.mcp_identity import scope_allows_mcp_tool


def test_ambiguous_alias_is_not_a_grant():
    registry = {
        "wire_one": {"server": "first", "remote_name": "probe"},
        "wire_two": {"server": "second", "remote_name": "wire_one"},
    }
    assert not scope_allows_mcp_tool({"wire_one"}, "mcp:first:probe", registry)
