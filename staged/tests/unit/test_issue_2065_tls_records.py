"""TLS key-share reporting across retries and fragmented relay packets."""

import ssl

from plugins.hub.secure_session import TLSRecordPacket
from tests.unit.test_secure_session import _complete_handshake, _new_pair


def test_server_retry_reports_final_key_share(monkeypatch):
    original = ssl.SSLContext.set_alpn_protocols

    def classical_server(context, protocols):
        if context.protocol == ssl.PROTOCOL_TLS_SERVER:
            context.set_ecdh_curve("prime256v1")
        original(context, protocols)

    monkeypatch.setattr(ssl.SSLContext, "set_alpn_protocols", classical_server)
    client, server = _new_pair()
    _complete_handshake(client, server)
    assert client.negotiated_group == server.negotiated_group == "secp256r1"
    assert not client.post_quantum and not server.post_quantum


def test_fragmented_server_flight_preserves_negotiated_group():
    client, server = _new_pair()
    first = client.start()
    server.start()
    flight = server.receive(first).packet
    split = len(flight.data) // 2
    assert not client.receive(TLSRecordPacket(flight.session_id, 0, flight.data[:split])).established
    update = client.receive(TLSRecordPacket(flight.session_id, 1, flight.data[split:]))
    assert update.established and update.packet is not None
    assert server.receive(update.packet).established
    assert client.negotiated_group == server.negotiated_group
