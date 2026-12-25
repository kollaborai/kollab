"""Terminal MCP status describes HTTP sign-in and connection state honestly."""

from types import SimpleNamespace

from kollabor.commands.mcp_command import MCPCommandHandler
from kollabor_agent.mcp_manager import MCPManager
from kollabor_tui.status.mcp_status_view import MCPStatusView


def test_terminal_reports_sign_in_for_protected_http_server(tmp_path):
    manager = MCPManager(mcp_dir=tmp_path / "mcp")
    manager.upsert_server("protected", {"type": "http", "url": "https://example.com/mcp", "enabled": True})
    integration = SimpleNamespace(server_connections={}, tool_registry={}, server_errors={"protected": "auth_required"})
    status = manager.get_server_status("protected", integration)
    result = MCPCommandHandler.__new__(MCPCommandHandler)._format_test_result("protected", status)
    assert "SIGN-IN REQUIRED" in result.message
    assert "Agent Settings" in result.message
    assert "npm packages" not in result.message


def test_terminal_distinguishes_active_connection_from_a_probe():
    handler = MCPCommandHandler.__new__(MCPCommandHandler)
    result = handler._format_test_result("docs", {"enabled": True, "connected": True, "tool_count": 1})
    assert "CONNECTED" in result.message
    assert "no new request was sent" in result.message


def test_terminal_lists_connected_server_even_when_it_has_no_tools():
    integration = SimpleNamespace(
        server_connections={
            "resources": SimpleNamespace(initialized=True), "offline": SimpleNamespace(initialized=False)
        },
        mcp_servers={"resources": {}, "offline": {}},
        tool_registry={},
    )
    text = "\n".join(MCPStatusView(integration).render())
    assert "1/2 servers" in text
    assert "+ resources: 0 tools" in text
    assert "+ offline:" not in text
