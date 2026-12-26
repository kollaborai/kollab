"""Issuer matching does not normalize any part of the published string."""

import httpx2
import pytest
from mcp.client.auth import OAuthFlowError
from mcp.shared.auth import OAuthMetadata

from kollabor_agent.mcp_oauth import MCPAuthorization
from kollabor_agent.mcp_oauth_storage import MCPTokenStorage


@pytest.mark.asyncio
@pytest.mark.parametrize(("published", "alternative"), [
    ("https://FIXTURE.test/api/auth", "https://fixture.test/api/auth"),
    ("https://fixture.test:443/api/auth", "https://fixture.test/api/auth"),
    ("https://fixture.test/api/%61uth", "https://fixture.test/api/auth"),
    ("https://fixture.test/api/auth/", "https://fixture.test/api/auth"),
    ("HTTPS://fixture.test/api/auth", "https://fixture.test/api/auth"),
])
async def test_exact_issuer_variants_are_preserved(published, alternative):
    storage = MCPTokenStorage("fixture", "https://fixture.test/mcp")
    auth = MCPAuthorization("https://fixture.test/mcp", "http://127.0.0.1:54321/callback", storage)
    protected = {"resource": "https://fixture.test/mcp", "authorization_servers": [published]}
    metadata = {
        "issuer": published,
        "authorization_endpoint": "https://fixture.test/api/authorize",
        "token_endpoint": "https://fixture.test/api/token",
        "authorization_response_iss_parameter_supported": True,
    }
    await auth.provider._capture_issuer(httpx2.Response(200, json=protected), resource=True)
    await auth.provider._capture_issuer(httpx2.Response(200, json=metadata), resource=False)
    auth.provider.context.oauth_metadata = OAuthMetadata.model_validate(metadata)
    auth.validate_response_issuer(published)
    with pytest.raises(OAuthFlowError):
        auth.validate_response_issuer(alternative)
    mismatched_metadata = {**metadata, "issuer": alternative}
    with pytest.raises(OAuthFlowError):
        await auth.provider._capture_issuer(httpx2.Response(200, json=mismatched_metadata), resource=False)
    auth.cancel()
