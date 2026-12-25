"""Callback completion stays bound to its original operation and endpoint."""

import asyncio
from unittest.mock import AsyncMock

import pytest

import kollabor_agent.mcp_integration as integration_module
from kollabor_agent.mcp_integration import MCPIntegration

OPERATION = "a" * 32
ENDPOINT = "b" * 64
CALLBACK = "https://callback.example/callback"


@pytest.fixture
def integration(tmp_path, monkeypatch):
    monkeypatch.setattr(integration_module, "_REMOTE_AUTH_FENCES", {})
    instance = MCPIntegration(workspace=tmp_path)
    instance.fenced_mcp_server_identity = lambda _name: ENDPOINT
    instance.fenced_mcp_recovery_scope = lambda: "1:2"
    instance.begin_remote_mcp_authorization = AsyncMock(return_value={"status": "authorization_required"})
    instance.complete_remote_mcp_authorization = AsyncMock(return_value={"status": "connected"})
    instance.abandon_mcp_authorization_start = AsyncMock()
    return instance


@pytest.mark.asyncio
async def test_completion_requires_original_server_and_endpoint(integration):
    await integration.begin_fenced_remote_mcp_authorization("one", CALLBACK, OPERATION, ENDPOINT, "1:2")
    with pytest.raises(ValueError):
        await integration.complete_fenced_remote_mcp_authorization(
            "one", OPERATION, "c" * 64, "state", None, "code", None
        )
    with pytest.raises(ValueError):
        await integration.complete_fenced_remote_mcp_authorization(
            "other", OPERATION, ENDPOINT, "state", None, "code", None
        )
    integration.complete_remote_mcp_authorization.assert_not_awaited()
    assert await integration.complete_fenced_remote_mcp_authorization(
        "one", OPERATION, ENDPOINT, "state", None, "code", None
    ) == {"status": "connected"}
    integration.complete_remote_mcp_authorization.assert_awaited_once_with(
        "one", OPERATION, "state", None, "code", None
    )


@pytest.mark.asyncio
async def test_cleanup_waits_for_completion_to_settle(integration):
    await integration.begin_fenced_remote_mcp_authorization("one", CALLBACK, OPERATION, ENDPOINT, "1:2")
    entered, release, completed = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def finish(*_args):
        entered.set()
        await release.wait()
        completed.set()
        return {"status": "connected"}

    async def abandon(*_args):
        assert completed.is_set()

    integration.complete_remote_mcp_authorization.side_effect = finish
    integration.abandon_mcp_authorization_start.side_effect = abandon
    completion = asyncio.create_task(integration.complete_fenced_remote_mcp_authorization(
        "one", OPERATION, ENDPOINT, "state", None, "code", None
    ))
    await entered.wait()
    cleanup = asyncio.create_task(integration.abandon_fenced_remote_mcp_authorization(None, OPERATION))
    asyncio.get_running_loop().call_soon(release.set)
    assert await completion == {"status": "connected"}
    await cleanup
    integration.abandon_mcp_authorization_start.assert_awaited_once_with("one", OPERATION)


@pytest.mark.asyncio
async def test_cleanup_rejects_completion_while_in_progress_and_afterward(integration):
    await integration.begin_fenced_remote_mcp_authorization("one", CALLBACK, OPERATION, ENDPOINT, "1:2")
    entered, release = asyncio.Event(), asyncio.Event()

    async def abandon(*_args):
        entered.set()
        await release.wait()

    integration.abandon_mcp_authorization_start.side_effect = abandon
    cleanup = asyncio.create_task(integration.abandon_fenced_remote_mcp_authorization(None, OPERATION))
    await entered.wait()
    try:
        with pytest.raises(ValueError):
            await integration.complete_fenced_remote_mcp_authorization(
                "one", OPERATION, ENDPOINT, "state", None, "code", None
            )
    finally:
        release.set()
        await cleanup
    with pytest.raises(ValueError):
        await integration.complete_fenced_remote_mcp_authorization(
            "one", OPERATION, ENDPOINT, "state", None, "code", None
        )
    integration.complete_remote_mcp_authorization.assert_not_awaited()
