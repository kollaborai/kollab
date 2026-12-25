"""Both successful and denied OAuth callbacks must match the selected issuer."""

import asyncio
from urllib.parse import quote

import pytest
from mcp.shared.auth import OAuthMetadata

from kollabor_agent.mcp_integration import MCPIntegration
from kollabor_agent.mcp_oauth import MCPAuthorization


@pytest.mark.asyncio
@pytest.mark.parametrize("denied", [False, True])
async def test_wrong_or_missing_issuer_does_not_consume_callback(denied):
    integration = MCPIntegration.__new__(MCPIntegration)
    integration._oauth_attempts = {}
    integration._oauth_callbacks = {}
    integration._oauth_results = {}
    completed = asyncio.Event()
    callback_uri = ""
    attempt_id = "fixture-attempt"
    expected_issuer = "https://issuer.example/auth"

    async def begin(name, uri):
        nonlocal callback_uri
        callback_uri = uri
        authorization = MCPAuthorization("https://server.example/mcp", uri, object())
        authorization.provider.context.oauth_metadata = OAuthMetadata(
            issuer=expected_issuer,
            authorization_endpoint="https://issuer.example/authorize",
            token_endpoint="https://issuer.example/token",
            authorization_response_iss_parameter_supported=True,
        )
        integration._oauth_attempts[attempt_id] = (name, authorization, None)
        return {"status": "authorization_required", "attempt_id": attempt_id,
                "authorization_url": "https://issuer.example/authorize?state=fixture-state"}

    async def cancel(attempt):
        integration._oauth_attempts.pop(attempt, None)
        completed.set()

    async def complete(attempt, code, state, issuer):
        assert attempt == attempt_id and code == "fixture-code"
        assert state == "fixture-state" and issuer == expected_issuer
        integration._oauth_attempts.pop(attempt, None)
        completed.set()

    integration.begin_mcp_authorization = begin
    integration.cancel_mcp_authorization = cancel
    integration.complete_mcp_authorization = complete
    await integration.begin_local_mcp_authorization("fixture")
    port = int(callback_uri.split(":")[2].split("/")[0])

    async def request(issuer):
        param = "error=access_denied" if denied else "code=fixture-code"
        suffix = "" if issuer is None else "&iss=" + quote(issuer, safe="")
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(f"GET /callback?{param}&state=fixture-state{suffix} HTTP/1.1\r\n"
                     f"Host: 127.0.0.1:{port}\r\n\r\n".encode())
        await writer.drain()
        response = await reader.read()
        writer.close()
        await writer.wait_closed()
        return response

    try:
        assert b"400 Bad Request" in await request("https://wrong.example/auth")
        assert b"400 Bad Request" in await request(None)
        assert not completed.is_set()
        assert b"200 OK" in await request(expected_issuer)
        await asyncio.wait_for(completed.wait(), timeout=30)
        assert integration._oauth_results[attempt_id] == ("fixture", "denied" if denied else "connected")
    finally:
        receiver = integration._oauth_callbacks.get(attempt_id)
        if receiver:
            await receiver.close()
