"""Client metadata responses are bounded and cannot redirect or hide encoding."""

import httpx2
import pytest
import pytest_asyncio
from mcp.client.auth import OAuthFlowError

import kollabor_agent.mcp_oauth_storage as storage_module
import kollabor_ai.oauth.token_storage as token_storage
from kollabor_agent.mcp_oauth import MCPAuthorization


@pytest_asyncio.fixture
async def auth(monkeypatch, tmp_path):
    monkeypatch.setattr(token_storage, "_get_oauth_dir", lambda: tmp_path)
    store = storage_module.MCPTokenStorage(
        "server", "https://resource.example/mcp", client_metadata_url="https://client.example/client.json"
    )
    authorization = MCPAuthorization(
        "https://resource.example/mcp",
        "http://127.0.0.1:54321/callback",
        store,
        client_metadata_url="https://client.example/client.json",
    )
    yield authorization
    authorization.cancel()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "headers"),
    [
        (302, {"content-type": "application/json", "location": "https://other.example/client.json"}),
        (200, {"content-type": "text/html"}),
        (200, {"content-type": "application/json", "content-encoding": "gzip"}),
        (503, {"content-type": "application/json"}),
    ],
)
async def test_unacceptable_metadata_responses_fail_closed(auth, status, headers):
    class Stream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            yield b"{}"

    response = httpx2.Response(status, headers=headers, stream=Stream())
    with pytest.raises(OAuthFlowError):
        await auth.provider._check_client_document(response)
    await response.aclose()


@pytest.mark.asyncio
async def test_metadata_body_is_stopped_at_the_receive_limit(auth):
    chunks = []

    class Stream(httpx2.AsyncByteStream):
        async def __aiter__(self):
            for chunk in (b"x" * 65536, b"x", b"not-read"):
                chunks.append(len(chunk))
                yield chunk

    response = httpx2.Response(200, headers={"content-type": "application/json"}, stream=Stream())
    with pytest.raises(OAuthFlowError):
        await auth.provider._check_client_document(response)
    assert chunks == [65536, 1]
    await response.aclose()
