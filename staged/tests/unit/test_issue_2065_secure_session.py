"""Regression coverage for secure-session TLS negotiation and key loading."""

import ssl

import pytest

import plugins.hub.secure_session as secure_session
from tests.unit.test_secure_session import (
    ALICE_CERT,
    ALICE_KEY,
    ALICE_SEED,
    BOB_CERT,
    BOB_KEY,
    BOB_SEED,
    _complete_handshake,
    _new_pair,
)


def test_session_loads_only_encrypted_private_key(monkeypatch):
    written = []
    original = secure_session._write_private_file

    def record(path, contents):
        if path.name == "identity-key.pem":
            written.append(bytes(contents).splitlines()[0])
        original(path, contents)

    monkeypatch.setattr(secure_session, "_write_private_file", record)
    secure_session.SecureSession(ALICE_SEED, BOB_KEY, BOB_CERT, role="client")
    assert written == [b"-----BEGIN ENCRYPTED PRIVATE KEY-----"]


def test_negotiated_group_and_cipher_are_reported():
    client, server = _new_pair()
    _complete_handshake(client, server)
    assert client.negotiated_group == server.negotiated_group
    assert client.negotiated_group
    assert client.post_quantum == server.post_quantum
    assert client.post_quantum == (client.negotiated_group == "X25519MLKEM768")
    assert client._tls.cipher()[0] in {
        "TLS_AES_256_GCM_SHA384", "TLS_CHACHA20_POLY1305_SHA256"
    }
    if ssl.OPENSSL_VERSION_INFO >= (3, 5):
        assert client.negotiated_group == "X25519MLKEM768"
        assert client.post_quantum


def test_classical_handshake_fails_closed_when_post_quantum_required(monkeypatch):
    original = ssl.SSLContext.set_alpn_protocols

    def classical(context, protocols):
        context.set_ecdh_curve("prime256v1")
        original(context, protocols)

    monkeypatch.setattr(ssl.SSLContext, "set_alpn_protocols", classical)
    client = secure_session.SecureSession(
        ALICE_SEED, BOB_KEY, BOB_CERT, role="client", require_post_quantum=True
    )
    server = secure_session.SecureSession(BOB_SEED, ALICE_KEY, ALICE_CERT, role="server")
    with pytest.raises(secure_session.SecureSessionError, match="post.quantum"):
        _complete_handshake(client, server)
    assert not client.established
