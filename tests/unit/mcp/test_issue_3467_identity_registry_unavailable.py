"""Missing built-in identity information must fail MCP scope checks closed."""

from kollabor_agent import tool_registry
from kollabor_agent.mcp_identity import scope_allows_mcp_tool


def test_scope_denies_when_builtin_registry_is_unavailable(monkeypatch):
    def unavailable():
        raise RuntimeError('fixture registry unavailable')

    monkeypatch.setattr(tool_registry, 'get_registry', unavailable)
    registry = {'wire': {'server': 'fixture', 'remote_name': 'file-read'}}
    assert not scope_allows_mcp_tool(['mcp:fixture:file-read'], 'wire', registry)
    assert not scope_allows_mcp_tool(['mcp'], 'wire', registry)
