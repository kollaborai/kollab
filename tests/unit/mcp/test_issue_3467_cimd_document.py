"""Client metadata must identify this client and cover its actual callback."""

import json

import pytest

from kollabor_agent.mcp_client_metadata import validate_client_metadata_document

CLIENT_ID = "https://client.example/mcp/client.json?version=public"


def document(**updates):
    value = {
        "client_id": CLIENT_ID,
        "client_name": "Kollab",
        "redirect_uris": ["http://127.0.0.1/callback", "https://callback.example/return"],
        "token_endpoint_auth_method": "none",
    }
    value.update(updates)
    return json.dumps(value).encode()


@pytest.mark.parametrize(
    "callback",
    [
        "http://127.0.0.1:54321/callback",
        "https://callback.example/return",
    ],
)
def test_valid_document_covers_loopback_or_exact_remote_callback(callback):
    validate_client_metadata_document(CLIENT_ID, document(), callback)


@pytest.mark.parametrize(
    "raw,callback",
    [
        (document(client_id="https://client.example/other"), "https://callback.example/return"),
        (document(client_name=""), "https://callback.example/return"),
        (document(client_secret="fixture-secret"), "https://callback.example/return"),
        (document(token_endpoint_auth_method="client_secret_basic"), "https://callback.example/return"),
        (document(), "https://callback.example:444/return"),
        (document(), "http://127.0.0.1:54321/other"),
        (document(), "http://localhost:54321/callback"),
        (document(redirect_uris=["http://@127.0.0.1/callback"]), "http://127.0.0.1:54321/callback"),
        (document(redirect_uris=["HTTP://127.0.0.1/callback"]), "http://127.0.0.1:54321/callback"),
        (document(redirect_uris=["http://127.0.0.1:0/callback"]), "http://127.0.0.1:54321/callback"),
        (b'{"client_id":"x","client_id":"y"}', "https://callback.example/return"),
        (b"x" * 65537, "https://callback.example/return"),
    ],
)
def test_invalid_document_is_rejected_without_echoing_contents(raw, callback):
    with pytest.raises(ValueError) as error:
        validate_client_metadata_document(CLIENT_ID, raw, callback)
    assert "fixture-secret" not in str(error.value)
