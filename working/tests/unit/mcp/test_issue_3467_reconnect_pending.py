"""A stale grant must be reconciled before the same server reconnects."""

import pytest
from test_issue_3467_grant_siblings import _setup


@pytest.mark.asyncio
async def test_reconnect_waits_until_grant_revocation_is_available(monkeypatch, tmp_path):
    monkeypatch.delenv("KOLLAB_PLUGIN_RUN_TOOLS", raising=False)
    integration, executor = _setup(monkeypatch, tmp_path, ["file-read"])
    bus = integration.event_bus
    service = bus.service
    try:
        await integration.connect_mcp_server("first")
        alias = next(iter(integration.tool_registry))
        bus.service = None
        await integration.disconnect_mcp_server("first")
        await integration.connect_mcp_server("first")
        assert "first" not in integration.server_connections
        assert integration.server_errors["first"] == "scope_revoke_pending"

        bus.service = service
        service.config["plugins.mcp.auto_grant_mcp_tools"] = False
        await integration.connect_mcp_server("first")
        assert executor._check_bundle_scope("mcp_tool", tool_name=alias) is not None
    finally:
        bus.service = service
        await integration.shutdown()
