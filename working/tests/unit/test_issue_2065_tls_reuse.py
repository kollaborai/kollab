"""Secure TLS contexts can be reused only for matching identities and roles."""

import plugins.hub.secure_session as secure_session
from plugins.hub.secure_session import SecureSession
from tests.unit.test_secure_session import ALICE_CERT, ALICE_KEY, ALICE_SEED, BOB_CERT, BOB_KEY, BOB_SEED


def test_pinned_peer_certificate_is_parsed_once(monkeypatch):
    parsed_certificates = []
    original = secure_session.x509.load_pem_x509_certificate

    def record(certificate_pem):
        parsed_certificates.append(certificate_pem)
        return original(certificate_pem)

    monkeypatch.setattr(
        secure_session.x509, "load_pem_x509_certificate", record
    )
    secure_session.SecureSession(ALICE_SEED, BOB_KEY, BOB_CERT, role="client")

    assert parsed_certificates == [BOB_CERT]


def test_context_reuse_is_scoped_to_both_peers_and_role():
    first = SecureSession(ALICE_SEED, BOB_KEY, BOB_CERT, role="client")
    second = SecureSession(ALICE_SEED, BOB_KEY, BOB_CERT, role="client")
    server = SecureSession(ALICE_SEED, BOB_KEY, BOB_CERT, role="server")
    other = SecureSession(BOB_SEED, ALICE_KEY, ALICE_CERT, role="client")
    assert first._context is second._context
    assert first._context is not server._context
    assert first._context is not other._context
