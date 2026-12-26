"""Older issuers that do not advertise the issuer parameter remain usable."""

import pytest
from mcp.client.auth import OAuthFlowError
from mcp.shared.auth import OAuthMetadata

from kollabor_agent.mcp_oauth import MCPAuthorization


@pytest.mark.asyncio
@pytest.mark.parametrize("advertised", [None, False])
async def test_legacy_issuer_can_omit_iss_but_cannot_send_a_wrong_one(advertised):
    authorization = MCPAuthorization("https://server.example/mcp", "http://127.0.0.1:1234/callback", object())
    authorization.provider.context.oauth_metadata = OAuthMetadata(
        issuer="https://issuer.example/auth",
        authorization_endpoint="https://issuer.example/authorize",
        token_endpoint="https://issuer.example/token",
        authorization_response_iss_parameter_supported=advertised,
    )
    authorization.validate_response_issuer(None)
    authorization.validate_response_issuer("https://issuer.example/auth")
    with pytest.raises(OAuthFlowError):
        authorization.validate_response_issuer("https://other.example/auth")
