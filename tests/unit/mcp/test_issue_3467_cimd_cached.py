"""A cached issuer still checks client metadata on scope step-up."""

import asyncio

import httpx2
import pytest
from mcp.client.auth import OAuthFlowError
from mcp.shared.auth import OAuthClientInformationFull, OAuthMetadata, OAuthToken

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent.mcp_oauth import MCPAuthorization


@pytest.mark.asyncio
async def test_cached_step_up_rechecks_metadata_before_opening_browser(monkeypatch, tmp_path):
    vault = {}
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    monkeypatch.setattr(storage_module, "read_credential_copies_checked",
                        lambda key, *, require_keyring=False: (True, (vault.get(key), None), bool(require_keyring)))
    monkeypatch.setattr(storage_module, "write_inventory_checked",
                        lambda key, value, *, use_keyring: storage_module._keyring_set(key, value))
    monkeypatch.setattr(storage_module, "_keyring_set", lambda key, value: vault.__setitem__(key, value) or True)
    client_id, issuer = "https://client.example/client.json", "https://issuer.example/auth"
    store = storage_module.MCPTokenStorage("server", "https://resource.example/mcp", client_metadata_url=client_id)
    async with store.lease():
        await store.set_client_info(OAuthClientInformationFull(client_id=client_id, issuer=issuer))
        await store.set_tokens(OAuthToken(access_token="fixture-token"))
    auth = MCPAuthorization(
        "https://resource.example/mcp", "http://127.0.0.1:12345/callback", store, client_metadata_url=client_id
    )
    auth.provider.context.oauth_metadata = OAuthMetadata(
        issuer=issuer,
        authorization_endpoint="https://issuer.example/authorize",
        token_endpoint="https://issuer.example/token",
        client_id_metadata_document_supported=True,
    )
    auth.provider.raw_metadata_issuer = issuer
    flow = auth.provider.async_auth_flow(httpx2.Request("POST", "https://resource.example/mcp"))
    step, challenge = None, None
    try:
        request = await flow.__anext__()
        response = httpx2.Response(
            403,
            request=request,
            headers={
                "WWW-Authenticate": 'Bearer error="insufficient_scope", scope="read"',
            },
        )
        step = asyncio.create_task(flow.asend(response))
        challenge = asyncio.create_task(auth.challenge())
        done, _ = await asyncio.wait((step, challenge), timeout=30, return_when=asyncio.FIRST_COMPLETED)
        assert step in done
        metadata_request = await step
        assert str(metadata_request.url) == client_id
        invalid = httpx2.Response(
            200,
            request=metadata_request,
            headers={"content-type": "application/json"},
            json={"client_id": "https://other.example/client.json"},
        )
        with pytest.raises(OAuthFlowError):
            await flow.asend(invalid)
    finally:
        auth.cancel()
        await asyncio.gather(*(item for item in (step, challenge) if item is not None), return_exceptions=True)
        await flow.aclose()
