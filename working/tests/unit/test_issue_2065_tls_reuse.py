"""Secure TLS contexts can be reused only for matching identities and roles."""

from plugins.hub.secure_session import SecureSession
from tests.unit.test_secure_session import ALICE_CERT, ALICE_KEY, ALICE_SEED, BOB_CERT, BOB_KEY, BOB_SEED


def test_context_reuse_is_scoped_to_both_peers_and_role():
    first = SecureSession(ALICE_SEED, BOB_KEY, BOB_CERT, role="client")
    second = SecureSession(ALICE_SEED, BOB_KEY, BOB_CERT, role="client")
    server = SecureSession(ALICE_SEED, BOB_KEY, BOB_CERT, role="server")
    other = SecureSession(BOB_SEED, ALICE_KEY, ALICE_CERT, role="client")
    assert first._context is second._context
    assert first._context is not server._context
    assert first._context is not other._context
