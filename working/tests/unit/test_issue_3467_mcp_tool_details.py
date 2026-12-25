"""Human-readable MCP tool labels keep their permission identities."""

from types import SimpleNamespace

import pytest
from kollabor_engine.routes import sessions

import kollabor_agent.mcp_integration as integration_module
from kollabor.commands.mcp_command import MCPCommandHandler
from kollabor.state.local import LocalStateService
from kollabor.state.snapshots import McpServerInfo, McpSnapshot
from kollabor_agent.mcp_manager import MCPManager
from kollabor_tui.status.mcp_status_view import MCPStatusView


@pytest.mark.asyncio
async def test_tool_label_crosses_snapshot_and_engine_without_replacing_identity(monkeypatch, tmp_path):
    class Connection:
        def __init__(self, name, url):
            self.initialized = False

        async def connect(self):
            self.initialized = True
            return True

        async def initialize(self):
            return True

        async def list_tools(self):
            return [
                {"name": "read_report", "title": "Read the report", "inputSchema": {"type": "object"}},
                {
                    "name": "download", "annotations": {"title": "Download\n\u202ereport"},
                    "inputSchema": {"type": "object"},
                },
                {"name": "long", "title": "x" * 300, "inputSchema": {"type": "object"}},
            ]

        async def close(self):
            self.initialized = False

    monkeypatch.setattr(integration_module.MCPIntegration, "_load_mcp_config", lambda self: None)
    monkeypatch.setattr(integration_module, "MCPHttpConnection", Connection)
    integration = integration_module.MCPIntegration(workspace=tmp_path)
    config = {"type": "http", "url": "https://example.com/mcp", "enabled": True}
    integration.mcp_servers["reports"] = config
    integration.session_servers["reports"] = config
    try:
        await integration._connect_and_list_tools("reports", config["url"])
        identities = {tool["remote_name"]: name for name, tool in integration.tool_registry.items()}
        identity = identities["read_report"]
        assert identity != "read_report"
        state = LocalStateService(SimpleNamespace(mcp_integration=integration), None)
        wire = (await state.get_mcp_state()).to_dict()
        assert set(wire["servers"][0]) == {"name", "enabled", "connected", "tool_count", "tools"}
        restored = McpSnapshot.from_dict(wire)
        assert set(restored.servers[0].tools) == set(identities.values())
        extra = (await state.get_mcp_server_details())["reports"]
        details = {item["name"]: item["display_name"] for item in extra["tool_details"]}
        assert details[identity] == "Read the report"
        assert details[identities["download"]] == "Download��report"
        assert len(details[identities["long"]]) == 256 and details[identities["long"]].endswith("…")
        grouped = MCPManager(mcp_dir=tmp_path / "mcp").list_tools(integration)["tools"]
        tool = next(item for item in grouped["reports"] if item["name"] == identity)
        assert tool["display_name"] == "Read the report"
        command = MCPCommandHandler.__new__(MCPCommandHandler)._format_tools_result(grouped, None)
        assert "Read the report" in command.message
        assert "Read the report" in "\n".join(MCPStatusView(integration).render())
        monkeypatch.setattr(sessions, "get_session_registry", lambda: {"session": SimpleNamespace(state=state)})
        reply = await sessions.get_session_mcp("session")
        assert {item["name"]: item["display_name"] for item in reply["servers"]["reports"]["tool_details"]} == details
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
async def test_optional_details_rpc_round_trip_and_old_daemon_fallback():
    from unittest.mock import AsyncMock

    from kollabor.state.handlers import register_state_handlers
    from kollabor.state.remote import RemoteStateService
    from kollabor_rpc.errors import RpcMethodNotFound

    class Bridge:
        def __init__(self):
            self.handlers = {}

        def register(self, name, handler):
            self.handlers[name] = handler

        async def call(self, name, params, timeout=None):
            if name not in self.handlers:
                raise RpcMethodNotFound(name)
            return await self.handlers[name](params)

    bridge = Bridge()
    state = SimpleNamespace(get_mcp_server_details=AsyncMock(return_value={"reports": {"connected": True}}))
    register_state_handlers(bridge, state)
    remote = RemoteStateService(bridge)
    assert await remote.get_mcp_server_details() == {"reports": {"connected": True}}
    bridge.handlers.pop("state.get_mcp_server_details")
    assert await remote.get_mcp_server_details() == {}


def test_stale_details_are_not_attached_to_a_different_tool_set():
    server = SimpleNamespace(name="reports", connected=True, tools=["current"])
    details = {"reports": {"connected": True, "tool_ids": ["old"], "tool_details": [{"name": "old"}]}}
    assert sessions._matching_mcp_details(server, details)["tool_details"] == []


def test_existing_positional_snapshot_constructor_keeps_its_tool_names():
    server = McpServerInfo("reports", True, True, 1, ["existing-tool"])
    assert server.tools == ["existing-tool"]
    assert server.error_code == ""
