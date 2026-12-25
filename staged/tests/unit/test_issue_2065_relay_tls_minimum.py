"""The relay WebSocket must refuse TLS versions below TLS 1.3."""

import ssl

import pytest

import plugins.hub.relay_client as relay_client


class ConnectorCaptured(Exception):
    pass


@pytest.mark.asyncio
async def test_relay_websocket_requires_tls_13(monkeypatch, tmp_path):
    captured = {}

    def capture_connector(**kwargs):
        captured["context"] = kwargs["ssl"]
        raise ConnectorCaptured

    monkeypatch.setattr(relay_client.aiohttp, "TCPConnector", capture_connector)
    client = relay_client.RelayClient(tmp_path / "workspace", state_dir=tmp_path / "state")

    with pytest.raises(ConnectorCaptured):
        await client._connection()

    assert captured["context"].minimum_version is ssl.TLSVersion.TLSv1_3
