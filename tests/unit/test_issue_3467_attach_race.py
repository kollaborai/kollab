"""A failed attach must not undo a later direct agent action."""

from types import SimpleNamespace

import pytest

from kollabor.state.local import LocalStateService
from kollabor_agent.mcp_integration import MCPIntegration


@pytest.mark.xfail(strict=True, reason="Attach rollback does not track concurrent agent changes")
@pytest.mark.asyncio
async def test_failed_attach_preserves_later_direct_disconnect(monkeypatch, tmp_path):
    monkeypatch.setattr(MCPIntegration, "_load_mcp_config", lambda self: None)
    integration = MCPIntegration(workspace=tmp_path)
    integration.mcp_servers["example"] = {
        "type": "http", "url": "https://fixture.invalid/mcp", "enabled": True,
    }
    state = LocalStateService(SimpleNamespace(config={}, mcp_integration=integration), None)

    previous = await state.capture_mcp_overrides(["example"])
    # Model the first successful step of an attach that later fails.
    integration.session_servers["example"] = {"enabled": True}
    await integration.disconnect_mcp_server("example")
    assert integration.session_servers["example"]["enabled"] is False

    await state.restore_mcp_overrides(previous)

    assert integration.session_servers.get("example", {}).get("enabled") is False
