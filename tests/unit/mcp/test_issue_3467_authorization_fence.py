"""Generation-scoped fences prevent a delayed remote start after cleanup."""

import asyncio
from unittest.mock import AsyncMock

import pytest

import kollabor_agent.mcp_integration as integration_module
from kollabor_agent.mcp_integration import MCPIntegration

OPERATION = "a" * 32
ENDPOINT = "e" * 64
CALLBACK = "https://callback.example/mcp/return"


@pytest.fixture(autouse=True)
def isolated_fences(monkeypatch):
    monkeypatch.setattr(MCPIntegration, "fenced_mcp_recovery_scope", lambda _self: "1:2")
    monkeypatch.setattr(integration_module, "_REMOTE_AUTH_FENCES", {})
    monkeypatch.setattr(MCPIntegration, "fenced_mcp_server_identity", lambda _self, _name: ENDPOINT)


@pytest.mark.asyncio
async def test_cleanup_before_start_fences_late_request(tmp_path):
    integration = MCPIntegration(workspace=tmp_path)
    integration.abandon_mcp_authorization_start = AsyncMock()
    integration.begin_remote_mcp_authorization = AsyncMock()

    await integration.abandon_fenced_remote_mcp_authorization("one", OPERATION)
    with pytest.raises(ValueError):
        await integration.begin_fenced_remote_mcp_authorization("one", CALLBACK, OPERATION, ENDPOINT, "1:2")
    integration.begin_remote_mcp_authorization.assert_not_awaited()
    integration.abandon_mcp_authorization_start.assert_awaited_once_with("one", OPERATION)


@pytest.mark.asyncio
async def test_replacing_integration_cannot_drop_or_claim_process_fence(tmp_path):
    original = MCPIntegration(workspace=tmp_path)
    replacement = MCPIntegration(workspace=tmp_path)
    original.abandon_mcp_authorization_start = AsyncMock()
    replacement.abandon_mcp_authorization_start = AsyncMock()
    await original.abandon_fenced_remote_mcp_authorization("one", OPERATION)
    with pytest.raises(ValueError):
        await replacement.begin_fenced_remote_mcp_authorization("one", CALLBACK, OPERATION, ENDPOINT, "1:2")
    with pytest.raises(ValueError, match="owner changed"):
        await replacement.abandon_fenced_remote_mcp_authorization("one", OPERATION)
    replacement.abandon_mcp_authorization_start.assert_not_awaited()


@pytest.mark.asyncio
async def test_cleanup_waits_for_started_request_and_does_not_touch_sibling(tmp_path):
    integration = MCPIntegration(workspace=tmp_path)
    started, cancelled, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def begin(server, callback, *, _attempt_id, _endpoint_identity, _recovery_scope):
        assert (server, callback, _attempt_id, _endpoint_identity, _recovery_scope) == (
            "one", CALLBACK, OPERATION, ENDPOINT, "1:2"
        )
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            await release.wait()
            raise

    integration.begin_remote_mcp_authorization = begin
    integration.abandon_mcp_authorization_start = AsyncMock()
    starting = asyncio.create_task(
        integration.begin_fenced_remote_mcp_authorization("one", CALLBACK, OPERATION, ENDPOINT, "1:2")
    )
    await started.wait()
    cleanup = asyncio.create_task(integration.abandon_fenced_remote_mcp_authorization("one", OPERATION))
    await cancelled.wait()
    integration.abandon_mcp_authorization_start.assert_not_awaited()
    release.set()
    await cleanup
    with pytest.raises(asyncio.CancelledError):
        await starting
    integration.abandon_mcp_authorization_start.assert_awaited_once_with("one", OPERATION)
    with pytest.raises(ValueError):
        await integration.abandon_fenced_remote_mcp_authorization("sibling", OPERATION)


@pytest.mark.asyncio
async def test_failed_cleanup_can_retry_but_never_reopens_start(tmp_path):
    integration = MCPIntegration(workspace=tmp_path)
    integration.abandon_mcp_authorization_start = AsyncMock(side_effect=[ValueError("failed"), None])
    with pytest.raises(ValueError):
        await integration.abandon_fenced_remote_mcp_authorization("one", OPERATION)
    with pytest.raises(ValueError):
        await integration.begin_fenced_remote_mcp_authorization("one", CALLBACK, OPERATION, ENDPOINT, "1:2")
    await integration.abandon_fenced_remote_mcp_authorization("one", OPERATION)
    assert integration.abandon_mcp_authorization_start.await_count == 2


@pytest.mark.asyncio
async def test_retry_does_not_interrupt_start_cleanup_a_second_time(tmp_path):
    integration = MCPIntegration(workspace=tmp_path)
    started, cancelling, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    interrupts = []

    async def begin(*_args, **_kwargs):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            interrupts.append("first")
            cancelling.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                interrupts.append("second")
                raise
            raise

    integration.begin_remote_mcp_authorization = begin
    integration.abandon_mcp_authorization_start = AsyncMock()
    starting = asyncio.create_task(
        integration.begin_fenced_remote_mcp_authorization("one", CALLBACK, OPERATION, ENDPOINT, "1:2")
    )
    await started.wait()
    first = asyncio.create_task(integration.abandon_fenced_remote_mcp_authorization("one", OPERATION))
    await cancelling.wait()
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    asyncio.get_running_loop().call_soon(release.set)
    await integration.abandon_fenced_remote_mcp_authorization("one", OPERATION)
    with pytest.raises(asyncio.CancelledError):
        await starting
    assert interrupts == ["first"]
    integration.abandon_mcp_authorization_start.assert_awaited_once_with("one", OPERATION)


@pytest.mark.asyncio
async def test_fenced_start_uses_reserved_identifier(tmp_path):
    integration = MCPIntegration(workspace=tmp_path)
    integration.begin_mcp_authorization = AsyncMock(return_value={"status": "connected", "attempt_id": OPERATION})
    result = await integration.begin_fenced_remote_mcp_authorization("one", CALLBACK, OPERATION, ENDPOINT, "1:2")
    assert result["attempt_id"] == OPERATION
    assert integration_module._REMOTE_AUTH_FENCES[OPERATION].task is None
    integration.begin_mcp_authorization.assert_awaited_once_with(
        "one", CALLBACK, _attempt_id=OPERATION, _endpoint_identity=ENDPOINT, _recovery_scope="1:2"
    )
    with pytest.raises(ValueError):
        await integration.begin_fenced_remote_mcp_authorization("one", CALLBACK, OPERATION, ENDPOINT, "1:2")


@pytest.mark.asyncio
async def test_fence_capacity_blocks_new_operations_without_forgetting_old_ones(tmp_path):
    integration = MCPIntegration(workspace=tmp_path)
    integration.abandon_mcp_authorization_start = AsyncMock()
    for index in range(128):
        await integration.abandon_fenced_remote_mcp_authorization("one", f"{index:032d}")
    with pytest.raises(ValueError, match="capacity"):
        await integration.abandon_fenced_remote_mcp_authorization("one", "z" * 32)
    with pytest.raises(ValueError):
        await integration.begin_fenced_remote_mcp_authorization("one", CALLBACK, f"{0:032d}", ENDPOINT, "1:2")
    await integration.abandon_fenced_remote_mcp_authorization("one", f"{0:032d}")
