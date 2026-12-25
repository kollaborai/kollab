"""Cancellation during close must not lose a potentially running server."""

import asyncio

import pytest

from kollabor_agent import mcp_integration


@pytest.mark.asyncio
async def test_cancelled_close_remains_pending(monkeypatch, tmp_path):
    closing = asyncio.Event()
    blocked = asyncio.Event()

    class Connection:
        async def close(self):
            closing.set()
            await blocked.wait()

    monkeypatch.setattr(mcp_integration.MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = mcp_integration.MCPIntegration(workspace=tmp_path)
    connection = Connection()
    task = asyncio.create_task(integration._close_mcp_connection("one", connection))
    await closing.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert integration._pending_mcp_cleanup["one"] is connection
    assert integration.server_errors["one"] == "server_stop_failed"
    blocked.set()
    assert await integration._reconcile_mcp_cleanup("one")
