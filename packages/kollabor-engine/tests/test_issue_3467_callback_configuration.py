"""Experimental mailbox setup only reads scoped protected service credentials."""

import json
import logging

import pytest
from kollabor_engine.server import create_app

from kollabor_ai import profile_manager

REF = "mcp-callback-service-" + "a" * 32
SECRET = "T" * 43
RECORD = json.dumps({"callback_uri": "https://callback.example/callback", "secret": SECRET})


@pytest.mark.asyncio
async def test_explicit_configuration_loads_only_scoped_secret(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_AUTH_EXPERIMENTAL", "1")
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", "https://callback.example/callback")
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_MAILBOX_SECRET_REF", REF)
    calls = []
    monkeypatch.setattr(profile_manager, "_keyring_get", lambda key: calls.append(key) or RECORD)
    app = create_app()
    assert app.state.mcp_remote_authorization is None
    assert app.state.mcp_remote_authorization_pending.mailbox_enabled
    assert calls == [REF]
    assert SECRET not in caplog.text
    await app.state.mcp_remote_authorization_pending.close()
    await app.state.mcp_callback_mailbox.aclose()


@pytest.mark.parametrize("ref", ["", "openai-api-key", "mcp-callback-service-INVALID"])
def test_missing_or_invalid_reference_never_reads_another_secret(monkeypatch, ref):
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_AUTH_EXPERIMENTAL", "1")
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", "https://callback.example/callback")
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_MAILBOX_SECRET_REF", ref)
    monkeypatch.setattr(profile_manager, "_keyring_get", lambda _key: pytest.fail("unexpected credential read"))
    app = create_app()
    if ref:
        assert app.state.mcp_remote_authorization is None
        assert app.state.mcp_remote_authorization_pending is None
    else:
        assert app.state.mcp_remote_authorization is None
        assert not app.state.mcp_remote_authorization_pending.mailbox_enabled


@pytest.mark.parametrize("mode", ["missing", "error", "invalid-callback"])
def test_unavailable_secret_or_wrong_callback_fails_closed(monkeypatch, caplog, mode):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_AUTH_EXPERIMENTAL", "1")
    monkeypatch.setenv(
        "KOLLAB_MCP_REMOTE_CALLBACK_URI",
        "https://callback.example/other" if mode == "invalid-callback" else "https://callback.example/callback",
    )
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_MAILBOX_SECRET_REF", REF)

    def get(_key):
        if mode == "error":
            raise RuntimeError("synthetic-private-error")
        return None if mode == "missing" else RECORD

    monkeypatch.setattr(profile_manager, "_keyring_get", get)
    app = create_app()
    assert app.state.mcp_remote_authorization is None
    assert app.state.mcp_remote_authorization_pending is None
    assert "synthetic-private-error" not in caplog.text and SECRET not in caplog.text


def test_without_experimental_flag_no_callback_secret_is_read(monkeypatch):
    monkeypatch.delenv("KOLLAB_MCP_REMOTE_AUTH_EXPERIMENTAL", raising=False)
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", "https://callback.example/callback")
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_MAILBOX_SECRET_REF", REF)
    monkeypatch.setattr(profile_manager, "_keyring_get", lambda _key: pytest.fail("unexpected credential read"))
    app = create_app()
    assert app.state.mcp_remote_authorization is None and app.state.mcp_remote_authorization_pending is None


@pytest.mark.parametrize(
    "record",
    [
        json.dumps({"callback_uri": "https://other.example/callback", "secret": SECRET}),
        json.dumps({"callback_uri": "https://callback.example/callback", "secret": SECRET, "extra": "value"}),
        '{"callback_uri":"https://callback.example/callback","secret":"' + SECRET + '","secret":"' + SECRET + '"}',
        SECRET,
    ],
)
def test_secret_cannot_be_sent_to_an_unbound_callback_origin(monkeypatch, record, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_AUTH_EXPERIMENTAL", "1")
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_CALLBACK_URI", "https://callback.example/callback")
    monkeypatch.setenv("KOLLAB_MCP_REMOTE_MAILBOX_SECRET_REF", REF)
    monkeypatch.setattr(profile_manager, "_keyring_get", lambda _key: record)
    app = create_app()
    assert app.state.mcp_remote_authorization is None and app.state.mcp_remote_authorization_pending is None
    assert SECRET not in caplog.text
