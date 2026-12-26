"""The DSK-style challenge propagates its scopes through the OAuth flow."""

from urllib.parse import parse_qs, urlsplit

import pytest
import test_issue_3467_http_transport as transport_fixture

from kollabor_agent.mcp_oauth import MCPAuthorization


@pytest.mark.asyncio
async def test_non_root_issuer_challenge_preserves_dsk_scopes(monkeypatch, tmp_path):
    from starlette import responses

    scope = "dsk:read dsk:write offline_access"
    challenges = []
    original_response = responses.JSONResponse
    original_challenge = MCPAuthorization.challenge

    class ScopedResponse(original_response):
        def __init__(self, *args, **kwargs):
            headers = kwargs.get("headers")
            if kwargs.get("status_code") == 401 and headers:
                headers = dict(headers)
                headers["WWW-Authenticate"] += f', scope="{scope}"'
                kwargs["headers"] = headers
            super().__init__(*args, **kwargs)

    async def capture_challenge(self, *args, **kwargs):
        url = await original_challenge(self, *args, **kwargs)
        challenges.append(url)
        return url

    monkeypatch.setattr(responses, "JSONResponse", ScopedResponse)
    monkeypatch.setattr(MCPAuthorization, "challenge", capture_challenge)
    await transport_fixture.test_stored_oauth_refresh_rediscovers_non_root_issuer(
        monkeypatch, tmp_path, False
    )
    query = parse_qs(urlsplit(challenges[0]).query)
    assert query["scope"] == [scope]
    assert query["code_challenge_method"] == ["S256"]
