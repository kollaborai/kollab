"""A removal stop must match both the connection and its storage owner."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

import kollabor_agent.mcp_integration as integration_module
from kollabor_agent.mcp_connection_lease import MCPConnectionBusy, MCPConnectionRegistry
from kollabor_agent.mcp_oauth_storage import MCPTokenStorage


class Connection:
    def __init__(self, url, *, fail=False):
        self.url = url
        self.server_name = "fixture"
        self.initialized = True
        self.close = AsyncMock(side_effect=RuntimeError("fixture close failed") if fail else None)


async def connected(monkeypatch, root, url, *, fail=False):
    monkeypatch.setattr(integration_module, "get_config_directory", lambda: root)
    monkeypatch.setattr(integration_module.MCPIntegration, "_load_mcp_config", lambda _self: None)
    integration = integration_module.MCPIntegration(workspace=root)
    integration.mcp_servers["fixture"] = {"type": "http", "url": url, "enabled": True}
    connection = Connection(url, fail=fail)
    lease = await MCPConnectionRegistry(root / "oauth", "fixture", url).acquire()
    integration.server_connections["fixture"] = connection
    integration._active_connections.add(connection)
    integration._remember_mcp_connection_lease(connection, lease)
    return integration, connection


def scope(root):
    info = (root / "oauth").stat()
    return f"{info.st_dev}:{info.st_ino}"


@pytest.mark.asyncio
async def test_matching_connection_stops_before_removal_guard_enters(monkeypatch, tmp_path):
    url = "https://fixture.invalid/mcp"
    integration, connection = await connected(monkeypatch, tmp_path, url)
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", url)
    try:
        async def drain(operation_id):
            assert await integration.disconnect_mcp_identity("fixture", MCPTokenStorage._identity("fixture", url),
                                                             scope(tmp_path), operation_id) == "stopped"

        async with registry.forget_guard(drain=drain):
            assert "fixture" not in integration.server_connections
            connection.close.assert_awaited_once()
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
async def test_same_name_other_endpoint_is_not_disconnected(monkeypatch, tmp_path):
    global_url, project_url = "https://global.invalid/mcp", "https://project.invalid/mcp"
    integration, connection = await connected(monkeypatch, tmp_path, project_url)
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", global_url)
    try:
        async def drain(operation_id):
            result = await integration.disconnect_mcp_identity(
                "fixture", MCPTokenStorage._identity("fixture", global_url), scope(tmp_path), operation_id,
            )
            assert result == "unrelated"

        async with registry.forget_guard(drain=drain):
            assert integration.server_connections["fixture"] is connection
            connection.close.assert_not_awaited()
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
async def test_same_endpoint_other_storage_owner_is_not_disconnected(monkeypatch, tmp_path):
    url = "https://fixture.invalid/mcp"
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir(mode=0o700)
    second.mkdir(mode=0o700)
    registry = MCPConnectionRegistry(first / "oauth", "fixture", url)
    registry.ensure_ownership()
    integration, connection = await connected(monkeypatch, second, url)
    try:
        async def drain(operation_id):
            assert await integration.disconnect_mcp_identity("fixture", MCPTokenStorage._identity("fixture", url),
                                                             scope(first), operation_id) == "unrelated"

        async with registry.forget_guard(drain=drain):
            assert integration.server_connections["fixture"] is connection
            connection.close.assert_not_awaited()
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
async def test_mixed_pending_authorization_refuses_to_stop_either_identity(monkeypatch, tmp_path):
    url, other_url = "https://fixture.invalid/mcp", "https://other.invalid/mcp"
    integration, connection = await connected(monkeypatch, tmp_path, url)
    other = Connection(other_url)
    pending = asyncio.create_task(asyncio.Event().wait())
    pending._kollab_mcp_connection = other
    authorization = SimpleNamespace(cancel=Mock())
    integration._oauth_attempts["attempt"] = ("fixture", authorization, pending)
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", url)
    try:
        async def drain(operation_id):
            await integration.disconnect_mcp_identity("fixture", MCPTokenStorage._identity("fixture", url),
                                                      scope(tmp_path), operation_id)

        with pytest.raises(ValueError, match="identity changed"):
            async with registry.forget_guard(drain=drain):
                pytest.fail("Removal entered with mixed connection identities")
        connection.close.assert_not_awaited()
        authorization.cancel.assert_not_called()
        assert integration.server_connections["fixture"] is connection
    finally:
        integration._oauth_attempts.pop("attempt", None)
        pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
        await integration.shutdown()


@pytest.mark.asyncio
async def test_unknown_connection_identity_fails_closed(monkeypatch, tmp_path):
    url = "https://fixture.invalid/mcp"
    integration, connection = await connected(monkeypatch, tmp_path, url)
    connection.url = None
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", url)
    try:
        async def drain(operation_id):
            await integration.disconnect_mcp_identity("fixture", MCPTokenStorage._identity("fixture", url),
                                                      scope(tmp_path), operation_id)

        with pytest.raises(ValueError, match="identity is unavailable"):
            async with registry.forget_guard(drain=drain):
                pytest.fail("Removal entered without a verified connection identity")
        connection.close.assert_not_awaited()
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
async def test_late_stop_cannot_disconnect_a_new_connection(monkeypatch, tmp_path):
    url = "https://fixture.invalid/mcp"
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", url)
    operation = []

    async def drain(operation_id):
        operation.append(operation_id)

    async with registry.forget_guard(drain=drain):
        pass
    integration, connection = await connected(monkeypatch, tmp_path, url)
    try:
        with pytest.raises(ValueError, match="expired"):
            await integration.disconnect_mcp_identity(
                "fixture", MCPTokenStorage._identity("fixture", url), scope(tmp_path), operation[0],
            )
        assert integration.server_connections["fixture"] is connection
        connection.close.assert_not_awaited()
    finally:
        await integration.shutdown()


@pytest.mark.asyncio
async def test_failed_close_refuses_removal(monkeypatch, tmp_path):
    url = "https://fixture.invalid/mcp"
    integration, connection = await connected(monkeypatch, tmp_path, url, fail=True)
    registry = MCPConnectionRegistry(tmp_path / "oauth", "fixture", url)
    try:
        async def drain(operation_id):
            await integration.disconnect_mcp_identity("fixture", MCPTokenStorage._identity("fixture", url),
                                                      scope(tmp_path), operation_id)

        with pytest.raises(ValueError, match="did not stop"):
            async with registry.forget_guard(drain=drain):
                pytest.fail("Removal entered after an unconfirmed stop")
        with pytest.raises(MCPConnectionBusy):
            async with registry.forget_guard():
                pass
    finally:
        connection.close.side_effect = None
        await integration.shutdown()
