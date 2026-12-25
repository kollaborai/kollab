"""Step-up authorization retains the same exact issuer validation."""

import pytest
import test_issue_3467_exact_oauth_issuer as issuer_fixture


@pytest.mark.asyncio
@pytest.mark.parametrize("mismatch", [False, True])
async def test_stepup_uses_exact_issuer(monkeypatch, tmp_path, mismatch):
    response_class = issuer_fixture.JSONResponse

    class StepUpResponse(response_class):
        def __init__(self, *args, **kwargs):
            if kwargs.get("status_code") == 401:
                kwargs["status_code"] = 403
                headers = dict(kwargs["headers"])
                headers["WWW-Authenticate"] += ', error="insufficient_scope"'
                kwargs["headers"] = headers
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(issuer_fixture, "JSONResponse", StepUpResponse)
    await issuer_fixture.test_oauth_preserves_published_issuer_spelling(monkeypatch, tmp_path, mismatch)
