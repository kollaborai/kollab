"""Internal remote OAuth callbacks validate their configured origin and attempt."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp.shared.auth import OAuthMetadata

from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.mcp_oauth import MCPAuthorization


@pytest.fixture
def integration():
    instance = MCPIntegration.__new__(MCPIntegration)
    instance._oauth_attempts = {}
    instance._oauth_results = {}
    return instance


@pytest.mark.asyncio
@pytest.mark.parametrize("uri", ["", "http://callback.example/return", "https://user:pass@callback.example/return",
                                 "https://callback.example/return?extra=1", "https://callback.example/return#x",
                                 "https://callback.example/return\n", "https://callback.example:/return",
                                 "https://bad^host.example/return", "https://callback%2eexample/return"])
async def test_remote_start_requires_trusted_clean_https_callback(integration, monkeypatch, uri):
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", uri)
    integration.begin_mcp_authorization = AsyncMock()
    with pytest.raises(ValueError):
        await integration.begin_remote_mcp_authorization("fixture")
    integration.begin_mcp_authorization.assert_not_awaited()


@pytest.mark.asyncio
async def test_remote_start_uses_daemon_callback_configuration(integration, monkeypatch):
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", "https://callback.example/mcp/return")
    auth = active_attempt(integration)
    integration.begin_mcp_authorization = AsyncMock(return_value={
        "status": "authorization_required", "attempt_id": "attempt", "authorization_url": auth._challenge.result(),
    })
    result = await integration.begin_remote_mcp_authorization("fixture")
    integration.begin_mcp_authorization.assert_awaited_once_with("fixture", "https://callback.example/mcp/return")
    assert result["callback_uri"] == "https://callback.example/mcp/return"


@pytest.mark.asyncio
@pytest.mark.parametrize(("uri", "expected"), [
    ("https://callback.example", "https://callback.example"),
    ("https://[::1]:8443/return", "https://[::1]:8443/return"),
    ("https://CALLBACK.example:443/return", "https://callback.example/return"),
])
async def test_remote_start_accepts_valid_https_origins(integration, monkeypatch, uri, expected):
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", uri)
    integration.begin_mcp_authorization = AsyncMock(return_value={"status": "connected"})
    assert (await integration.begin_remote_mcp_authorization("fixture"))["status"] == "connected"
    integration.begin_mcp_authorization.assert_awaited_once_with("fixture", expected)


def active_attempt(integration):
    auth = MCPAuthorization("https://server.example/mcp", "https://callback.example/mcp/return", object())
    auth.provider.context.oauth_metadata = OAuthMetadata(
        issuer="https://issuer.example/auth",
        authorization_endpoint="https://issuer.example/authorize",
        token_endpoint="https://issuer.example/token",
        authorization_response_iss_parameter_supported=True,
    )
    auth._challenge.set_result(
        "https://issuer.example/authorize?state=fixture-state&redirect_uri=https%3A%2F%2Fcallback.example%2Fmcp%2Freturn"
    )
    integration._oauth_attempts["attempt"] = ("fixture", auth, None)
    integration._remote_oauth_attempts = {"attempt"}
    return auth


@pytest.mark.asyncio
@pytest.mark.parametrize("query", [
    "state=fixture-state", "state=fixture-state&state=other&redirect_uri=https%3A%2F%2Fcallback.example%2Fmcp%2Freturn",
    "state=fixture-state&redirect_uri=https%3A%2F%2Fwrong.example%2Freturn",
])
async def test_invalid_authorization_challenge_is_cancelled(integration, monkeypatch, query):
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", "https://callback.example/mcp/return")
    auth = active_attempt(integration)
    auth._challenge = asyncio.get_running_loop().create_future()
    auth._challenge.set_result("https://issuer.example/authorize?" + query)
    integration.begin_mcp_authorization = AsyncMock(return_value={
        "status": "authorization_required", "attempt_id": "attempt", "authorization_url": auth._challenge.result(),
    })
    integration.cancel_mcp_authorization = AsyncMock()
    with pytest.raises(ValueError):
        await integration.begin_remote_mcp_authorization("fixture")
    integration.cancel_mcp_authorization.assert_awaited_once_with("attempt")


@pytest.mark.asyncio
@pytest.mark.parametrize(("server", "state", "issuer", "code", "error"), [
    ("other", "fixture-state", "https://issuer.example/auth", "fixture-code", None),
    ("fixture", "wrong-state", "https://issuer.example/auth", "fixture-code", None),
    ("fixture", "fixture-state", None, "fixture-code", None),
    ("fixture", "fixture-state", "https://wrong.example/auth", "fixture-code", None),
    ("fixture", "fixture-state", None, None, "access_denied"),
    ("fixture", "fixture-state", "https://wrong.example/auth", None, "access_denied"),
    ("fixture", "fixture-state", "https://issuer.example/auth", "fixture-code", "access_denied"),
    ("fixture", "fixture-state", "https://issuer.example/auth", None, None),
    ("fixture", "fixture-state", "https://issuer.example/auth", "", None),
    ("fixture", "fixture-state", "https://issuer.example/auth", "fixture-code\n", None),
    ("fixture", "fixture-state", "https://issuer.example/auth", None, "access_denied\n"),
    ("fixture", "", "https://issuer.example/auth", "fixture-code", None),
])
async def test_invalid_remote_callbacks_do_not_consume_attempt(integration, server, state, issuer, code, error):
    auth = active_attempt(integration)
    integration.complete_mcp_authorization = AsyncMock()
    integration.cancel_mcp_authorization = AsyncMock()
    with pytest.raises(ValueError):
        await integration.complete_remote_mcp_authorization(server, "attempt", state, issuer, code, error)
    assert not auth._callback.done()
    integration.complete_mcp_authorization.assert_not_awaited()
    integration.cancel_mcp_authorization.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("denied", [False, True])
async def test_remote_callback_is_single_use_for_success_and_denial(integration, denied):
    auth = active_attempt(integration)

    async def complete(attempt, code, state, issuer):
        auth.complete(code=code, state=state, issuer=issuer)
        integration._oauth_attempts.pop(attempt)
        return {"status": "connected"}

    async def cancel(attempt):
        auth.cancel()
        integration._oauth_attempts.pop(attempt)

    integration.complete_mcp_authorization = complete
    integration.cancel_mcp_authorization = cancel
    result = await integration.complete_remote_mcp_authorization(
        "fixture", "attempt", "fixture-state", "https://issuer.example/auth",
        None if denied else "fixture-code", "access_denied" if denied else None,
    )
    assert result["status"] == ("denied" if denied else "connected")
    if denied:
        assert integration._oauth_results["attempt"] == ("fixture", "denied")
    with pytest.raises(ValueError):
        await integration.complete_remote_mcp_authorization(
            "fixture", "attempt", "fixture-state", "https://issuer.example/auth", "fixture-code", None,
        )


@pytest.mark.asyncio
async def test_remote_callback_cannot_replay_while_token_exchange_is_running(integration):
    auth = active_attempt(integration)
    started, finish = asyncio.Event(), asyncio.Event()

    async def complete(_attempt, code, state, issuer):
        auth.complete(code=code, state=state, issuer=issuer)
        started.set()
        await finish.wait()
        return {"status": "connected"}

    integration.complete_mcp_authorization = complete
    args = ("fixture", "attempt", "fixture-state", "https://issuer.example/auth", "fixture-code", None)
    task = asyncio.create_task(integration.complete_remote_mcp_authorization(*args))
    try:
        await asyncio.wait_for(started.wait(), 30)
        with pytest.raises(ValueError):
            await integration.complete_remote_mcp_authorization(*args)
        finish.set()
        assert (await asyncio.wait_for(task, 30))["status"] == "connected"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_remote_callback_cannot_consume_a_local_attempt(integration):
    auth = active_attempt(integration)
    integration._remote_oauth_attempts.clear()
    with pytest.raises(ValueError):
        await integration.complete_remote_mcp_authorization(
            "fixture", "attempt", "fixture-state", "https://issuer.example/auth", "fixture-code", None,
        )
    assert not auth._callback.done()


@pytest.mark.asyncio
async def test_cancelled_remote_completion_abandons_its_attempt(integration):
    auth = active_attempt(integration)
    started = asyncio.Event()

    async def complete(_attempt, code, state, issuer):
        auth.complete(code=code, state=state, issuer=issuer)
        started.set()
        await asyncio.Event().wait()

    integration.complete_mcp_authorization = complete
    integration.abandon_mcp_authorization_start = AsyncMock()
    task = asyncio.create_task(integration.complete_remote_mcp_authorization(
        "fixture", "attempt", "fixture-state", "https://issuer.example/auth", "fixture-code", None,
    ))
    try:
        await asyncio.wait_for(started.wait(), 30)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        integration.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", "attempt")
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_failed_remote_completion_abandons_its_attempt(integration):
    active_attempt(integration)
    integration.complete_mcp_authorization = AsyncMock(side_effect=RuntimeError("fixture failure"))
    integration.abandon_mcp_authorization_start = AsyncMock()
    with pytest.raises(RuntimeError):
        await integration.complete_remote_mcp_authorization(
            "fixture", "attempt", "fixture-state", "https://issuer.example/auth", "fixture-code", None,
        )
    integration.abandon_mcp_authorization_start.assert_awaited_once_with("fixture", "attempt")


@pytest.mark.asyncio
async def test_repeated_cancellation_does_not_interrupt_remote_cleanup(integration):
    auth = active_attempt(integration)
    started, cleaning, release, cleaned = (asyncio.Event() for _ in range(4))

    async def complete(_attempt, code, state, issuer):
        auth.complete(code=code, state=state, issuer=issuer)
        started.set()
        await asyncio.Event().wait()

    async def abandon(_name, _attempt):
        cleaning.set()
        await release.wait()
        cleaned.set()

    integration.complete_mcp_authorization = complete
    integration.abandon_mcp_authorization_start = abandon
    task = asyncio.create_task(integration.complete_remote_mcp_authorization(
        "fixture", "attempt", "fixture-state", "https://issuer.example/auth", "fixture-code", None,
    ))
    try:
        await asyncio.wait_for(started.wait(), 30)
        task.cancel()
        await asyncio.wait_for(cleaning.wait(), 30)
        task.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert cleaned.is_set()
    finally:
        release.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_remote_callback_rpc_remains_internal_and_preserves_values():
    from kollabor.state.handlers import register_state_handlers
    from kollabor.state.remote import RemoteStateService
    from kollabor_rpc import RpcCallerContext, RpcServer

    server = RpcServer()
    begin = AsyncMock(return_value={"status": "authorization_required"})
    complete = AsyncMock(return_value={"status": "connected"})
    register_state_handlers(server, SimpleNamespace(
        begin_remote_mcp_authorization=begin, complete_remote_mcp_authorization=complete,
    ))

    class Bridge:
        async def call(self, name, params, timeout=None):
            response = await server.handle_wire(
                {"action": "rpc_request", "request_id": "fixture", "method": name, "params": params},
                caller_context=RpcCallerContext.from_unix_peer(501),
            )
            assert response["error"] is None
            return response["result"]

    remote = RemoteStateService(Bridge())
    await remote.begin_remote_mcp_authorization("fixture")
    await remote.complete_remote_mcp_authorization("fixture", "attempt", "state", "https://issuer.example", "code", None)
    begin.assert_awaited_once_with("fixture")
    complete.assert_awaited_once_with("fixture", "attempt", "state", "https://issuer.example", "code", None)


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["state.begin_remote_mcp_authorization", "state.complete_remote_mcp_authorization"])
async def test_remote_callback_rpc_rejects_untrusted_caller_context(method):
    from kollabor.state.handlers import register_state_handlers
    from kollabor_rpc import RpcServer

    server = RpcServer()
    begin, complete = AsyncMock(), AsyncMock()
    register_state_handlers(server, SimpleNamespace(
        begin_remote_mcp_authorization=begin, complete_remote_mcp_authorization=complete,
    ))
    response = await server.handle_wire({
        "action": "rpc_request", "request_id": "fixture", "method": method,
        "params": {"name": "fixture", "attempt_id": "attempt", "state": "state", "code": "code",
                   "principal_id": "uid:501"},
    })
    assert response["result"]["error"]
    begin.assert_not_awaited()
    complete.assert_not_awaited()


@pytest.mark.asyncio
async def test_rpc_distinguishes_invalid_callback_from_exchange_failure():
    from kollabor.state.handlers import register_state_handlers
    from kollabor.state.remote import RemoteStateService
    from kollabor_agent.mcp_oauth import InvalidRemoteMCPCallback
    from kollabor_rpc import RpcCallerContext, RpcServer

    server = RpcServer()
    complete = AsyncMock(side_effect=InvalidRemoteMCPCallback("private detail"))
    register_state_handlers(server, SimpleNamespace(complete_remote_mcp_authorization=complete))

    class Bridge:
        async def call(self, name, params, timeout=None):
            response = await server.handle_wire(
                {"action": "rpc_request", "request_id": "fixture", "method": name, "params": params},
                caller_context=RpcCallerContext.from_unix_peer(501),
            )
            assert response["error"] is None
            return response["result"]

    with pytest.raises(InvalidRemoteMCPCallback) as error:
        await RemoteStateService(Bridge()).complete_remote_mcp_authorization(
            "fixture", "attempt", "state", None, "code", None,
        )
    assert "private detail" not in str(error.value)
