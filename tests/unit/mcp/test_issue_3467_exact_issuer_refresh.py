"""Token refresh rediscovers and validates the original issuer spelling."""

import pytest
import test_issue_3467_http_transport as transport_fixture


@pytest.mark.asyncio
@pytest.mark.parametrize("issuer_changed", [False, True])
async def test_refresh_with_noncanonical_issuer(monkeypatch, tmp_path, issuer_changed):
    from starlette import responses

    original = responses.JSONResponse
    canonical = "https://fixture.test/api/auth"
    published = "https://FIXTURE.test:443/api/auth"

    class PreservedIssuerResponse(original):
        def __init__(self, content, *args, **kwargs):
            if isinstance(content, dict):
                content = dict(content)
                if content.get("issuer") == canonical:
                    content["issuer"] = published
                if content.get("authorization_servers") == [canonical]:
                    content["authorization_servers"] = [published]
            super().__init__(content, *args, **kwargs)

    monkeypatch.setattr(responses, "JSONResponse", PreservedIssuerResponse)
    await transport_fixture.test_stored_oauth_refresh_rediscovers_non_root_issuer(
        monkeypatch, tmp_path, issuer_changed
    )
