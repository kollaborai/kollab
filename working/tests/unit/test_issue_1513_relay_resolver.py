"""Regression coverage for resolver injection in local relay tests."""

from plugins.hub.relay_client import RelayClient


def test_relay_client_accepts_a_test_resolver(tmp_path):
    resolver = object()

    client = RelayClient(tmp_path, state_dir=tmp_path / "state", resolver=resolver)

    assert client._resolver is resolver
